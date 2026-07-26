"""Scan & Translate routes — OCR, map, translate, export.

Uses multi-signal mapping engine (mapping.py) for OCR→template alignment:
  Pass 1: BBox proximity (when OCR provides bbox data)
  Pass 2: Anchor text + content heuristics
  Pass 3: Sequential fallback (lowest confidence)
"""
from flask import Blueprint, request, jsonify, send_file
from bs4 import BeautifulSoup, NavigableString
import os
import re
import uuid
import json
import time
import tempfile
from docx import Document
from ..services.vision_service import extract_document
from ..services.translator import translate_batch
from ..services.export_service import html_to_pdf, _build_export_html, _html_to_pdf_puppeteer, _weasyprint_pdf
from ..services.mapping import map_blocks_to_template, FieldMatchResult
from ..services.template_parser import parse_docx_structure, generate_template_registry
from ..config import TEMPLATES_DIR, OUTPUT_DIR, SUPPORTED_LANGUAGES

bp = Blueprint('scan_translate', __name__)

_jobs: dict[str, dict] = {}

_indic_re = re.compile(r'[\u0900-\u0D7F\u0600-\u06FF]')
_norm = lambda s: re.sub(r'\s+', ' ', s).strip().lower()
_placeholder_re = re.compile(r'^\[.*\]$')
_numeric_re = re.compile(r'^[\d\s$€£.,()%+\-/:]+$')


def _clean_translation(text: str) -> str:
    """Strip verbose prefixes Sarvam sometimes adds to translations."""
    if not text:
        return text
    text = text.strip()
    patterns = [
        r'^The translation of the given (?:Marathi|Hindi|Bengali|Tamil|Telugu|Kannada|Malayalam|Gujarati|Punjabi|Odia) text\s*"[^"]*"\s*to English is\s*"([^"]*)"\.?$',
        r'^Translation:\s*"([^"]*)"\.?$',
        r'^"([^"]*)"$',
    ]
    for pat in patterns:
        m = re.match(pat, text, re.IGNORECASE)
        if m:
            return m.group(1)
    return text


def _extract_blocks_for_translation(vision_meta: dict) -> tuple[dict, list]:
    """
    Walk JSON blocks from Sarvam Vision metadata and extract every piece of text.
    Returns (texts_map, units):
      texts_map: { key: text } where key = "blockId:L0" or "blockId:r0c1:L2"
      units: [ { key, text, block_id, block_idx, layout_tag, is_table, row, col, line_idx }, ... ]
    """
    texts_map = {}
    units = []
    blocks = vision_meta.get('blocks', [])

    for block_idx, block in enumerate(blocks):
        block_id = block.get('block_id', f'block_{block_idx:03d}')
        layout_tag = block.get('layout_tag', '')
        block_text = block.get('text', '')
        short_id = block_id.split('_')[-1] if '_' in block_id else block_id

        if layout_tag == 'table':
            tbl_soup = BeautifulSoup(block_text, 'html.parser')
            for tr_idx, tr in enumerate(tbl_soup.find_all('tr')):
                cells = tr.find_all(['td', 'th'])
                for col_idx, cell in enumerate(cells):
                    cell_html = str(cell)
                    cell_nl = re.sub(r'<br\s*/?>', '\n', cell_html, flags=re.IGNORECASE)
                    cell_text = BeautifulSoup(cell_nl, 'html.parser').get_text()
                    lines = [l.strip() for l in cell_text.split('\n') if l.strip()]
                    for line_idx, line in enumerate(lines):
                        key = f'{short_id}:r{tr_idx}c{col_idx}:L{line_idx}'
                        texts_map[key] = line
                        units.append({
                            'key': key, 'text': line,
                            'block_id': block_id, 'block_idx': block_idx,
                            'layout_tag': layout_tag, 'is_table': True,
                            'row': tr_idx, 'col': col_idx, 'line_idx': line_idx,
                        })
        else:
            lines = [l.strip() for l in block_text.split('\n') if l.strip()]
            for line_idx, line in enumerate(lines):
                key = f'{short_id}:L{line_idx}'
                texts_map[key] = line
                units.append({
                    'key': key, 'text': line,
                    'block_id': block_id, 'block_idx': block_idx,
                    'layout_tag': layout_tag, 'is_table': False,
                    'row': None, 'col': None, 'line_idx': line_idx,
                })

    return texts_map, units


def _apply_block_translations_to_html(extracted_html, vision_meta, translations, texts_map):
    """Apply translations directly into Sarvam-extracted HTML by matching blocks to HTML elements.

    For table blocks: finds <table>, iterates <tr>/<td>, replaces each line.
    For non-table blocks: finds matching element, replaces NavigableString children.
    Returns the translated HTML string.
    """
    soup = BeautifulSoup(extracted_html, 'html.parser')
    blocks = vision_meta.get('blocks', [])

    trans_index = {}
    for key, text in texts_map.items():
        translated = translations.get(key)
        if translated:
            trans_index[key] = translated

    def _short_id(block_id):
        return block_id.split('_')[-1] if '_' in block_id else block_id

    BLOCK_ELEM_TAGS = ['p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'header', 'footer', 'div', 'section', 'article']
    all_elems = []
    for tag in BLOCK_ELEM_TAGS:
        for el in soup.find_all(tag):
            if el.find(BLOCK_ELEM_TAGS[:-2]):
                continue
            t = _norm(el.get_text())
            if t:
                all_elems.append((el, t))

    def _find_best_element(block_text_raw, used_elem_ids):
        needle = _norm(BeautifulSoup(block_text_raw, 'html.parser').get_text() if '<' in block_text_raw else block_text_raw)
        if not needle:
            return None
        for el, et in all_elems:
            if id(el) not in used_elem_ids and et == needle:
                return el
        best_el, best_score = None, 0
        for el, et in all_elems:
            if id(el) in used_elem_ids:
                continue
            common = len(set(needle.split()) & set(et.split()))
            if common > best_score:
                best_score = common
                best_el = el
        return best_el if best_score >= 1 else None

    def _find_best_table(block_text_raw, used_elem_ids):
        block_soup = BeautifulSoup(block_text_raw, 'html.parser')
        needle = _norm(block_soup.get_text())
        if not needle:
            return None
        needle_words = set(needle.split())
        best_tbl, best_score = None, 0
        for tbl in soup.find_all('table'):
            if id(tbl) in used_elem_ids:
                continue
            tbl_words = set(_norm(tbl.get_text()).split())
            common = len(needle_words & tbl_words)
            if common > best_score:
                best_score = common
                best_tbl = tbl
        return best_tbl if best_score >= 1 else None

    used_elem_ids = set()

    for block_idx, block in enumerate(blocks):
        block_id = block.get('block_id', f'block_{block_idx:03d}')
        layout_tag = block.get('layout_tag', '')
        block_text = block.get('text', '')
        short_id = _short_id(block_id)

        if layout_tag == 'table':
            tbl_el = _find_best_table(block_text, used_elem_ids)
            if tbl_el is None:
                continue
            used_elem_ids.add(id(tbl_el))

            html_rows = tbl_el.find_all('tr')
            vis_tbl_soup = BeautifulSoup(block_text, 'html.parser')
            vis_rows = vis_tbl_soup.find_all('tr')

            for tr_idx, (html_tr, vis_tr) in enumerate(zip(html_rows, vis_rows)):
                html_cells = html_tr.find_all(['td', 'th'])
                vis_cells = vis_tr.find_all(['td', 'th'])

                for col_idx, (html_cell, vis_cell) in enumerate(zip(html_cells, vis_cells)):
                    cell_nl = re.sub(r'<br\s*/?>', '\n', str(html_cell), flags=re.IGNORECASE)
                    orig_lines = [l.strip() for l in BeautifulSoup(cell_nl, 'html.parser').get_text().split('\n') if l.strip()]

                    new_lines = []
                    line_idx_counter = 0
                    for line in orig_lines:
                        trans_key = f'{short_id}:r{tr_idx}c{col_idx}:L{line_idx_counter}'
                        translated = trans_index.get(trans_key)
                        if translated and _indic_re.search(line):
                            new_lines.append(translated)
                        else:
                            new_lines.append(line)
                        line_idx_counter += 1

                    html_cell.clear()
                    for i, nl in enumerate(new_lines):
                        if i > 0:
                            html_cell.append(BeautifulSoup('<br/>', 'html.parser').find('br'))
                        html_cell.append(NavigableString(nl))
        else:
            elem = _find_best_element(block_text, used_elem_ids)
            if elem is None:
                continue
            used_elem_ids.add(id(elem))

            line_idx_counter = 0
            nav_strings = [c for c in elem.descendants if isinstance(c, NavigableString)]
            for nav_str in nav_strings:
                raw = str(nav_str)
                sub_lines = raw.split('\n')
                new_sub_lines = []
                for sub_line in sub_lines:
                    stripped = sub_line.strip()
                    if stripped and _indic_re.search(stripped):
                        trans_key = f'{short_id}:L{line_idx_counter}'
                        translated = trans_index.get(trans_key)
                        if translated:
                            new_sub_lines.append(sub_line.replace(stripped, translated, 1))
                        else:
                            new_sub_lines.append(sub_line)
                        line_idx_counter += 1
                    else:
                        if stripped:
                            line_idx_counter += 1
                        new_sub_lines.append(sub_line)
                new_raw = '\n'.join(new_sub_lines)
                if new_raw != raw:
                    nav_str.replace_with(NavigableString(new_raw))

    return str(soup)


def _fill_template_html(template_html: str, translation_map: dict) -> str:
    """Replace placeholder text in parsed template HTML with translated values."""
    import html as _html_mod
    soup = BeautifulSoup(template_html, 'html.parser')
    replaced = 0

    sorted_map = sorted(translation_map.items(), key=lambda x: len(x[0]), reverse=True)

    BLOCK_TAGS = ['p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'td', 'th', 'li']
    used_keys = set()

    for el in soup.find_all(BLOCK_TAGS):
        el_text = el.get_text()
        for key, value in sorted_map:
            if not key or not value or key in used_keys:
                continue
            if key in el_text:
                new_text = el_text.replace(key, value)
                el.clear()
                el.append(BeautifulSoup(_html_mod.escape(new_text), 'html.parser'))
                used_keys.add(key)
                replaced += 1
                break

    for key, value in sorted_map:
        if not key or not value or key in used_keys:
            continue
        for node in soup.find_all(string=lambda t, k=key: t and k in t):
            node.replace_with(node.replace(key, value))
            used_keys.add(key)
            replaced += 1
            break

    return str(soup)


@bp.route('/api/scan-translate', methods=['POST'])
def scan_translate():
    if 'file' not in request.files:
        return jsonify({"error": "No file uploaded"}), 400

    file = request.files['file']
    language = request.form.get('language', 'hi-IN')
    template_name = request.form.get('template_name', '')

    if language not in SUPPORTED_LANGUAGES:
        return jsonify({"error": f"Unsupported language: {language}"}), 400

    if not template_name:
        return jsonify({"error": "template_name is required"}), 400

    template_path = os.path.join(TEMPLATES_DIR, template_name)
    if not os.path.exists(template_path):
        return jsonify({"error": "Template not found"}), 404

    job_id = str(uuid.uuid4())[:8]
    _jobs[job_id] = {"status": "processing", "created_at": time.time()}

    try:
        file_bytes = file.read()
        mime_type = file.content_type or 'application/pdf'

        # Step 1: Run Sarvam Document Intelligence OCR
        extraction = extract_document(file_bytes, mime_type, language, job_id)

        # Step 2: Parse template HTML
        parsed = parse_docx_structure(template_path, template_name)
        template_html = parsed["html"]

        # Step 3: Generate template registry (auto-extract placeholders from DOCX)
        registry = generate_template_registry(template_path, template_name)

        # Step 4: Extract text blocks from OCR metadata
        vision_meta = {'blocks': []}
        for b in extraction.blocks:
            block_dict = {
                'block_id': b.block_id,
                'text': b.text,
                'layout_tag': b.layout_tag,
                'reading_order': b.reading_order,
                'page': b.page,
            }
            if b.bbox_relative:
                block_dict['bbox_relative'] = {
                    'left': b.bbox_relative.left,
                    'top': b.bbox_relative.top,
                    'width': b.bbox_relative.width,
                    'height': b.bbox_relative.height,
                }
            vision_meta['blocks'].append(block_dict)

        texts_to_translate, _units = _extract_blocks_for_translation(vision_meta)

        # Step 5: Filter Indic texts and translate
        indic_texts = {k: v for k, v in texts_to_translate.items() if _indic_re.search(v)}
        non_indic_fill_texts = {}
        for k, v in texts_to_translate.items():
            if k in indic_texts:
                continue
            if not v or not v.strip():
                continue
            if _placeholder_re.match(v.strip()):
                continue
            if _numeric_re.match(v.strip()):
                continue
            non_indic_fill_texts[k] = v

        translations = translate_batch(indic_texts, source_lang=language) if indic_texts else {}
        translations = {k: _clean_translation(v) for k, v in translations.items()}

        # Step 6: Apply translations back into extracted HTML
        all_translations = dict(translations)
        for k, v in non_indic_fill_texts.items():
            all_translations[k] = v
        translated_extracted_html = ''
        if extraction.extracted_html:
            translated_extracted_html = _apply_block_translations_to_html(
                extraction.extracted_html, vision_meta, all_translations, texts_to_translate
            )

        # Step 7: Build translation map using multi-signal mapping engine
        _sentinel = '\x00'
        merged_texts = dict(indic_texts)
        merged_trans = dict(translations)
        for k, v in non_indic_fill_texts.items():
            merged_texts[k] = v
            merged_trans[k] = v + _sentinel

        # Also include numeric texts (phone, date, amounts, invoice numbers)
        # These don't need translation but must be available for template mapping
        for k, v in texts_to_translate.items():
            if k in merged_texts:
                continue
            v_stripped = v.strip() if v else ''
            if not v_stripped:
                continue
            if _placeholder_re.match(v_stripped):
                continue
            if _numeric_re.match(v_stripped):
                merged_texts[k] = v
                merged_trans[k] = v + _sentinel

        match_results = map_blocks_to_template(
            vision_meta, merged_trans, merged_texts, template_path, registry,
        )

        # Convert FieldMatchResult dict to simple {placeholder: value} for template fill
        translation_map = {}
        confidence_details = {}
        for ph, fm in match_results.items():
            val = fm.translated_text.rstrip(_sentinel)
            translation_map[ph] = val
            confidence_details[ph] = {
                'original_text': fm.original_text,
                'translated_text': val,
                'confidence': fm.confidence,
                'match_method': fm.match_method,
            }

        # Step 8: Fill template HTML with translations
        filled_html = _fill_template_html(template_html, translation_map)

        # Step 9: Prefer template-filled HTML; fall back to sarvam's translated extracted HTML
        preview_html = filled_html if filled_html else translated_extracted_html

        # Compute summary stats
        total_matches = len(match_results)
        high_conf = sum(1 for fm in match_results.values() if fm.confidence == 'high')
        med_conf = sum(1 for fm in match_results.values() if fm.confidence == 'medium')
        low_conf = sum(1 for fm in match_results.values() if fm.confidence == 'low')

        # Store job data for download
        _jobs[job_id].update({
            "status": "completed",
            "translated_html": preview_html,
            "template_name": template_name,
            "translation_map": translation_map,
        })

        return jsonify({
            "job_id": job_id,
            "translated_html": preview_html,
            "status": "completed",
            "texts_translated": len(indic_texts),
            "translation_map": translation_map,
            "confidence_summary": {
                "total": total_matches,
                "high": high_conf,
                "medium": med_conf,
                "low": low_conf,
            },
            "confidence_details": confidence_details,
            "template_registry": {
                "total_placeholders": registry.total_placeholders if registry else 0,
                "matched_fields": total_matches,
            },
        })

    except Exception as e:
        _jobs[job_id] = {"status": "failed", "error": str(e)}
        return jsonify({"error": str(e), "job_id": job_id}), 500


@bp.route('/api/scan-translate/download', methods=['POST'])
def download_scan_pdf():
    data = request.get_json()
    html = data.get("html", "")
    title = data.get("title", "scanned_document")
    template_name = data.get("template_name", "")
    job_id = data.get("job_id", "")

    if not html:
        return jsonify({"error": "No HTML content"}), 400

    try:
        full_html = _build_export_html(html, template_name)

        try:
            pdf_bytes = _weasyprint_pdf(full_html)
        except Exception:
            pdf_bytes = _html_to_pdf_puppeteer(full_html)

        with tempfile.NamedTemporaryFile(suffix='.pdf', delete=False) as f:
            output_path = f.name
        with open(output_path, 'wb') as f:
            f.write(pdf_bytes)

        return send_file(output_path, mimetype='application/pdf', as_attachment=True,
                         download_name=f"{title}_translated.pdf")
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@bp.route('/api/scan-translate/<job_id>/status', methods=['GET'])
def scan_status(job_id):
    job = _jobs.get(job_id)
    if not job:
        return jsonify({"error": "Job not found"}), 404
    return jsonify({"job_id": job_id, **job})
