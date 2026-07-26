"""
Multi-signal field mapping engine for scan-translate.

ALGORITHM: Template-first matching
  For each [placeholder] in the template, find the BEST OCR value
  using a weighted combination of:
    1. Anchor similarity — label text next to the placeholder in the DOCX template
       matches label text next to the value in the OCR output
    2. Content heuristics — date/phone/amount/email patterns in the value
    3. Reading order proximity — OCR block order vs placeholder order
    4. BBox proximity — if OCR provides bounding boxes

This replaces the old OCR-block-first approach which was fundamentally broken
because OCR reading order != template placeholder order.
"""
from __future__ import annotations
import re
import time
import hashlib
from typing import Optional
from bs4 import BeautifulSoup
from docx import Document

from ..models.schemas import (
    TemplateEntry, TemplateField, ExtractedBlock, BBoxRelative,
    MappedField, MappedRow, MappedRepeatingField, MappingResult, SkipResult,
    TemplateFieldRegistry, TemplateRegistry, FieldMatchResult,
)


_INDIC_RE = re.compile(r'[\u0900-\u0D7F\u0600-\u06FF]')
_PLACEHOLDER_RE = re.compile(r'^\[.+\]$')
_NUM_RE = re.compile(r'^[\d\s.,\-/()$%+₹€£:]+$')
_NORM = lambda s: re.sub(r'\s+', ' ', s).strip().lower()

_INDIAN_CITIES = (
    'delhi|mumbai|bangalore|bengaluru|chennai|kolkata|pune|hyderabad|ahmedabad|'
    'jaipur|lucknow|nagpur|indore|bhopal|patna|vadodara|surat|rajkot|'
    'kanpur|noida|gurgaon|gurugram|faridabad|meerut|varanasi|agra|'
    'dehradun|chandigarh|coimbatore|madurai|thiruvananthapuram|visakhapatnam|'
    'vijayawada|nashik|thane|navi|mumbai|ghaziabad|'
    'दिल्ली|मुंबई|बैंगलोर|चेन्नई|कोलकाता|पुणे|हैदराबाद|अहमदाबाद|'
    'जयपुर|लखनऊ|नागपुर|इंदौर|भोपाल|पटना|सूरत|राजकोट|'
    'कानपुर|नोएडा|गुड़गांव|वाराणसी|आगरा|देहरादून|चंडीगढ़'
)


def _normalize_digits(s: str) -> str:
    return re.sub(r'[०-९]', lambda d: str(ord(d.group()) - 0x0966), s)


def _has_digits(s: str) -> bool:
    return bool(re.search(r'\d', s)) or bool(re.search(r'[०-९]', s))


def _is_placeholder(text: str) -> bool:
    return bool(_PLACEHOLDER_RE.match(text.strip()))


def _is_indic(text: str) -> bool:
    return bool(_INDIC_RE.search(text))


def _is_numeric_only(text: str) -> bool:
    return bool(_NUM_RE.match(text.strip()))


def _is_english(text: str) -> bool:
    return bool(re.match(r'^[\x00-\x7F]+$', text.strip()))


def _text_similarity(a: str, b: str) -> float:
    sa = set(_NORM(a).split())
    sb = set(_NORM(b).split())
    if not sa or not sb:
        return 0.0
    jaccard = len(sa & sb) / len(sa | sb)
    # Boost score if short anchor is fully contained in the other
    if len(sa) == 1 and len(sb) == 1:
        a_s, b_s = list(sa)[0], list(sb)[0]
        if a_s in b_s or b_s in a_s:
            return max(jaccard, 0.6)
    # Boost if one side's words are all contained in the other
    if sa <= sb or sb <= sa:
        jaccard = max(jaccard, 0.5)
    return jaccard


def _confidence_label(score: float) -> str:
    if score >= 0.55:
        return 'high'
    if score >= 0.3:
        return 'medium'
    return 'low'


def _placeholder_to_field_id(placeholder_text: str) -> str:
    inner = placeholder_text.strip('[] ').lower()
    inner = re.sub(r'[^a-z0-9\s]', '', inner)
    field_id = '_'.join(inner.split())
    return field_id or 'unknown'


# ─── Content Heuristics ──────────────────────────────────────────────────────

def content_score(field_id: str, text: str) -> float:
    t = _normalize_digits(text)
    t_norm = t.strip().lower()
    fi = field_id.lower()

    if any(k in fi for k in ('total', 'cost', 'amount', 'grand', 'subtotal')):
        has_total = bool(re.search(r'total|grand|amount|sum|subtotal', t_norm))
        has_currency = bool(re.search(r'[\$₹]|rs\.?|inr', t_norm))
        return (0.5 if has_total else 0) + (0.3 if has_currency else 0) + (0.2 if _has_digits(text) else 0)

    if any(k in fi for k in ('email', 'mail')):
        if re.search(r'@|email|mail', t_norm):
            return 0.8
        return 0

    if any(k in fi for k in ('phone', 'mobile', 'tel', 'fax', 'contact')):
        if re.search(r'@|email|mail', t_norm):
            return 0
        if re.match(r'^[\+\(]?\d[\d\s\-\(\)]{5,15}$', text.strip()):
            return 0.8
        if re.search(r'\(\d{3,4}\)\s*\d{3,4}[\-]?\d{3,4}', text):
            return 0.7
        if re.search(r'phone|mobile|tel|contact|fax', t_norm):
            return 0.5
        return 0

    if any(k in fi for k in ('invoice_no', 'invoice_number', 'bill_no', 'order_no', 'reference')):
        clean = re.sub(r'\s', '', t)
        if re.match(r'^[A-Z]{0,3}[\-/]?\d{3,}$', clean):
            return 0.6
        if re.match(r'^\d{3,}$', clean):
            return 0.5
        return 0

    if any(k in fi for k in ('date',)):
        if re.search(r'\d{1,2}[\/\-\.]\d{1,2}[\/\-\.]\d{2,4}', t):
            return 0.9
        if re.search(r'\d{1,2}\s*(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\s*\d{2,4}', t_norm):
            return 0.9
        if re.search(r'(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{1,2},?\s*\d{4}', t_norm):
            return 0.9
        return 0

    if any(k in fi for k in ('name',)):
        if len(text.strip()) > 1 and not _is_placeholder(text) and not _has_digits(text):
            return 0.4
        return 0

    if any(k in fi for k in ('company', 'vendor', 'firm')):
        if len(text.strip()) > 1 and not _is_placeholder(text) and not _has_digits(text):
            return 0.4
        return 0

    if any(k in fi for k in ('address', 'street', 'road')):
        if re.search(r'\d+.*(?:street|st|road|rd|avenue|ave|lane|ln|blvd|मार्ग|गली)', t_norm):
            return 0.7
        if re.search(r'mार्ग|गली|street|road|avenue|nagar|colony|phase|marg', text, re.I):
            return 0.6
        if re.search(r'\d+.*\w', text):
            return 0.4
        return 0

    if any(k in fi for k in ('gst', 'gstin', 'tax_id', 'pan', 'vat', 'gst_number')):
        if re.search(r'\d{2}[A-Z]{5}\d{4}[A-Z]\d[Z][A-Z\d]', text, re.I):
            return 0.9
        if re.search(r'[A-Z]{5}\d{4}[A-Z]', text):
            return 0.6
        return 0

    if any(k in fi for k in ('city', 'zip', 'pin_code', 'pincode', 'postal_code', 'state')):
        if re.search(r'\d{5,6}', t):
            return 0.7
        if re.search(_INDIAN_CITIES, t_norm):
            return 0.6
        return 0

    if any(k in fi for k in ('item', 'description', 'service', 'product')):
        if re.search(r'शुल्क|सेवा|विवरण|items|service|product|charge|fee|labor|labour', t_norm):
            return 0.4
        return 0

    if any(k in fi for k in ('tax',)):
        if re.search(r'tax|कर|बिक्री', t_norm):
            return 0.6
        return 0

    if any(k in fi for k in ('discount',)):
        if re.search(r'discount|छूट', t_norm):
            return 0.6
        return 0

    if any(k in fi for k in ('note', 'memo', 'message', 'thank', 'welcome')):
        if re.search(r'धन्यवाद|thank|welcome|note|memo|please', t_norm):
            return 0.5
        return 0

    return 0


# ─── Template Structure Extraction ───────────────────────────────────────────

def _build_context_from_registry(registry: TemplateRegistry) -> dict:
    """Build placeholder context dict from pre-computed registry data.

    This is preferred over _extract_template_context because the registry
    has already computed accurate anchor texts from the DOCX XML, handling
    merged cells and complex table layouts correctly.
    """
    context = {}
    for field in registry.fields:
        bbox_data = None
        if field.bbox_relative:
            bbox_data = {
                'left': field.bbox_relative.left,
                'top': field.bbox_relative.top,
                'width': field.bbox_relative.width,
                'height': field.bbox_relative.height,
            }
        context[field.placeholder_text] = {
            'anchor_labels': list(field.anchor_texts),
            'order_index': field.order_index,
            'is_in_table': field.is_in_table,
            'table_index': field.table_index,
            'row_index': field.row_index,
            'col_index': field.col_index,
            'bbox_relative': bbox_data,
        }
    return context


# ─── Template Structure Extraction ───────────────────────────────────────────

def _extract_template_context(template_path: str) -> dict:
    """Parse DOCX to extract for each placeholder: its anchor labels and position.

    Fallback when no registry is available. Includes fixes for:
    - Header row alignment: maps header[i] to column[i] instead of dumping all into column 0
    - Filters placeholder-to-placeholder anchors
    """
    context = {}
    if not template_path.endswith('.docx'):
        return context

    try:
        doc = Document(template_path)
    except Exception:
        return context

    order_idx = 0

    # From paragraphs
    for para in doc.paragraphs:
        text = para.text.strip()
        if text.startswith('['):
            prev_text = ''
            prev = para._p.getprevious()
            if prev is not None:
                from lxml import etree
                W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
                prev_texts = [t.text or '' for t in prev.findall('.//' + '{' + W + '}' + 't')]
                prev_text = ''.join(prev_texts).strip()
            context[text] = {
                'anchor_labels': [prev_text] if prev_text and not prev_text.startswith('[') else [],
                'order_index': order_idx,
                'is_in_table': False,
            }
            order_idx += 1

    # From tables
    for tbl in doc.tables:
        # Extract header texts indexed by column
        hdr_texts_by_col: dict[int, str] = {}
        if len(tbl.rows) > 1:
            hdr_cells_seen = set()
            hdr_col = 0
            for hdr_cell in tbl.rows[0].cells:
                hcid = id(hdr_cell._tc)
                if hcid not in hdr_cells_seen:
                    hdr_cells_seen.add(hcid)
                    ht = hdr_cell.text.strip()
                    if ht and not ht.startswith('['):
                        hdr_texts_by_col[hdr_col] = ht
                    hdr_col += 1

        for ri, row in enumerate(tbl.rows):
            cells_seen = set()
            unique_cells = []
            for cell in row.cells:
                cid = id(cell._tc)
                if cid not in cells_seen:
                    cells_seen.add(cid)
                    unique_cells.append(cell)

            for ci, cell in enumerate(unique_cells):
                cell_text = cell.text.strip()
                if cell_text.startswith('['):
                    # Find anchor labels: non-placeholder text in same row
                    anchor_labels = []
                    for other_cell in unique_cells:
                        other_text = other_cell.text.strip()
                        if other_text and not other_text.startswith('[') and other_text != cell_text:
                            anchor_labels.append(other_text)

                    # Add header text for THIS column only (fixed alignment)
                    if ri > 0 and ci in hdr_texts_by_col:
                        ht = hdr_texts_by_col[ci]
                        if ht and ht not in anchor_labels:
                            anchor_labels.append(ht)

                    context[cell_text] = {
                        'anchor_labels': anchor_labels,
                        'order_index': order_idx,
                        'is_in_table': True,
                        'table_index': len([f for f in context.values() if f.get('is_in_table')]),
                        'row_index': ri,
                        'col_index': ci,
                    }
                    order_idx += 1

    return context


def _extract_ocr_values(vision_meta: dict, texts_to_translate: dict, translations_map: dict) -> list[dict]:
    """Extract all translatable OCR values with their context.

    Anchor text is translated to English when possible, so it can be compared
    against English template labels.
    """
    orig_to_trans = {}
    for key, orig in texts_to_translate.items():
        trans = translations_map.get(key, '')
        if orig and trans and orig != trans:
            orig_to_trans[orig] = trans

    # Also build reverse lookup: original text -> translated text for anchor translation
    anchor_translations: dict[str, str] = {}
    for orig_text, trans_text in orig_to_trans.items():
        # Strip sentinel character from translations for anchor matching
        clean_trans = trans_text.rstrip('\x00')
        anchor_translations[orig_text] = clean_trans

    values = []
    blocks = vision_meta.get('blocks', [])

    for block_idx, block in enumerate(blocks):
        if isinstance(block, dict):
            layout_tag = block.get('layout_tag', '')
            block_text = block.get('text', '')
            reading_order = block.get('reading_order', block_idx)
            block_bbox = block.get('bbox_relative')
        else:
            layout_tag = block.layout_tag
            block_text = block.text
            reading_order = block.reading_order
            block_bbox = {
                'left': block.bbox_relative.left,
                'top': block.bbox_relative.top,
                'width': block.bbox_relative.width,
                'height': block.bbox_relative.height,
            } if block.bbox_relative else None

        if layout_tag == 'table':
            try:
                soup = BeautifulSoup(block_text, 'html.parser')
                thead = soup.find('thead')
                thead_texts = []
                if thead:
                    for th in thead.find_all(['th', 'td']):
                        thead_texts.append(th.get_text().strip())

                all_rows = soup.find_all('tr')
                data_rows = [tr for tr in all_rows if not tr.find_parent('thead')]

                for tr_idx, tr in enumerate(data_rows):
                    cells = tr.find_all(['td', 'th'])
                    for col_idx, cell in enumerate(cells):
                        cell_html = str(cell)
                        cell_nl = re.sub(r'<br\s*/?>', '\n', cell_html, flags=re.IGNORECASE)
                        cell_text = BeautifulSoup(cell_nl, 'html.parser').get_text()
                        lines = [l.strip() for l in cell_text.split('\n') if l.strip()]

                        # Find anchor for this cell (header text)
                        raw_anchor = thead_texts[col_idx] if col_idx < len(thead_texts) else ''
                        # Translate anchor to English for cross-language matching
                        translated_anchor = anchor_translations.get(raw_anchor, raw_anchor)

                        for line_idx, line in enumerate(lines):
                            trans = orig_to_trans.get(line)
                            if trans:
                                # Strip sentinel character for clean text matching
                                clean_trans = trans.rstrip('\x00')
                                values.append({
                                    'original': line,
                                    'translated': clean_trans,
                                    'reading_order': reading_order + tr_idx * 0.01 + col_idx * 0.001,
                                    'anchor_text': raw_anchor,
                                    'translated_anchor': translated_anchor,
                                    'is_table': True,
                                    'bbox': block_bbox,
                                })
            except Exception:
                pass
        else:
            lines = [l.strip() for l in block_text.split('\n') if l.strip()]
            for line_idx, line in enumerate(lines):
                trans = orig_to_trans.get(line)
                if trans:
                    clean_trans = trans.rstrip('\x00')
                    values.append({
                        'original': line,
                        'translated': clean_trans,
                        'reading_order': reading_order + line_idx * 0.01,
                        'anchor_text': '',
                        'translated_anchor': '',
                        'is_table': False,
                        'bbox': block_bbox,
                    })

    return values


# ─── Main Mapping Function ──────────────────────────────────────────────────

def map_blocks_to_template(
    vision_meta: dict,
    translations_map: dict,
    texts_to_translate: dict,
    template_path: str,
    registry: TemplateRegistry | None = None,
) -> dict[str, FieldMatchResult]:
    """
    Template-first mapping: for each [placeholder] in the template,
    find the best matching OCR value.

    Scoring per (placeholder, value) pair:
      anchor_similarity * 0.45
      + content_heuristic * 0.35
      + reading_order_proximity * 0.10
      + bbox_proximity * 0.10
    """
    # 1. Build template placeholder context — prefer registry, fallback to DOCX parse
    if registry and registry.fields:
        tmpl_context = _build_context_from_registry(registry)
    else:
        tmpl_context = _extract_template_context(template_path)
    if not tmpl_context:
        return {}

    placeholders = list(tmpl_context.keys())

    # 2. Build list of OCR values with their translated text
    ocr_values = _extract_ocr_values(vision_meta, texts_to_translate, translations_map)
    if not ocr_values:
        return {}

    # 3. For each placeholder, score every available OCR value
    used_value_indices: set[int] = set()
    translation_map: dict[str, FieldMatchResult] = {}

    # Sort placeholders by order_index
    sorted_placeholders = sorted(placeholders, key=lambda p: tmpl_context[p]['order_index'])

    for ph in sorted_placeholders:
        ph_ctx = tmpl_context[ph]
        field_id = _placeholder_to_field_id(ph)
        best_idx = -1
        best_score = -1.0

        for vi, val in enumerate(ocr_values):
            if vi in used_value_indices:
                continue

            score = _score_placeholder_value(ph, ph_ctx, field_id, val, ocr_values, vi)
            if score > best_score:
                best_score = score
                best_idx = vi

        # Only assign if score exceeds minimum threshold to avoid garbage matches
        if best_idx >= 0 and best_score >= 0.05:
            chosen = ocr_values[best_idx]
            used_value_indices.add(best_idx)

            # Determine match method from dominant signal
            method = _dominant_method(ph, ph_ctx, chosen, ocr_values, best_idx)

            translation_map[ph] = FieldMatchResult(
                placeholder=ph,
                original_text=chosen['original'],
                translated_text=chosen['translated'],
                confidence=_confidence_label(best_score),
                match_method=method,
            )

    return translation_map


def _score_placeholder_value(
    ph: str, ph_ctx: dict, field_id: str,
    val: dict, all_values: list[dict], val_idx: int,
) -> float:
    """Compute a 0..1 score for how well an OCR value matches a placeholder."""
    scores = []

    # Signal 1: Anchor similarity (weight 0.45)
    anchor_score = _anchor_similarity_score(ph_ctx, val)
    scores.append(('anchor', anchor_score, 0.45))

    # Signal 2: Content heuristics (weight 0.35)
    c_score = content_score(field_id, val['translated'])
    scores.append(('content', c_score, 0.35))

    # Signal 3: Reading order proximity (weight 0.10)
    order_score = _reading_order_score(ph_ctx['order_index'], val['reading_order'], len(all_values))
    scores.append(('order', order_score, 0.10))

    # Signal 4: BBox proximity (weight 0.10)
    bbox_score = _bbox_proximity_score(ph, val, ph_ctx)
    scores.append(('bbox', bbox_score, 0.10))

    total = sum(score * weight for _, score, weight in scores)
    return total


def _anchor_similarity_score(ph_ctx: dict, val: dict) -> float:
    """Score based on how well the OCR anchor text matches the template anchor labels.

    Uses translated_anchor (English) for cross-language matching against
    English template labels.
    """
    template_anchors = ph_ctx.get('anchor_labels', [])
    ocr_anchor = val.get('translated_anchor') or val.get('anchor_text', '')

    if not template_anchors or not ocr_anchor:
        return 0.0

    best = 0.0
    for ta in template_anchors:
        sim = _text_similarity(ocr_anchor, ta)
        if sim > best:
            best = sim

    # Also check if OCR value's translated text matches a template anchor
    val_text = val.get('translated', '')
    for ta in template_anchors:
        sim = _text_similarity(val_text, ta)
        if sim > best:
            best = sim

    return best


def _reading_order_score(ph_order: float, val_order: float, total_values: int) -> float:
    """Score based on reading order proximity. Normalize by total values."""
    if total_values <= 1:
        return 1.0
    max_dist = total_values
    dist = abs(ph_order - val_order)
    return max(0.0, 1.0 - dist / max_dist)


def _bbox_proximity_score(ph: str, val: dict, ph_ctx: dict | None = None) -> float:
    """Score based on bbox proximity if both template and OCR bboxes are available."""
    val_bbox = val.get('bbox')
    if not val_bbox or not ph_ctx:
        return 0.0
    ph_bbox = ph_ctx.get('bbox_relative')
    if not ph_bbox:
        return 0.0
    # Compute Euclidean distance between centers, normalized
    dx = val_bbox.get('left', 0) - ph_bbox.left
    dy = val_bbox.get('top', 0) - ph_bbox.top
    dist = (dx * dx + dy * dy) ** 0.5
    return max(0.0, 1.0 - dist * 2)


def _dominant_method(ph: str, ph_ctx: dict, val: dict, all_values: list[dict], val_idx: int) -> str:
    """Determine which signal contributed most to the match."""
    anchor_score = _anchor_similarity_score(ph_ctx, val)
    field_id = _placeholder_to_field_id(ph)
    c_score = content_score(field_id, val['translated'])

    if anchor_score > 0.4 and anchor_score >= c_score:
        return 'anchor'
    if c_score > 0.3 and c_score >= anchor_score:
        return 'content'
    order_score = _reading_order_score(ph_ctx['order_index'], val['reading_order'], len(all_values))
    if order_score > 0.7:
        return 'order'
    return 'sequential'


# ─── Legacy Interfaces (kept for backward compat) ───────────────────────────

def detect_repeating_rows_from_html(
    blocks: list[ExtractedBlock],
    thead_texts: list[str],
    col_count: int,
) -> tuple[str, list[MappedRow], Optional[str]]:
    for block in blocks:
        text = block.text.strip()
        if not text.startswith('<') or '<table' not in text.lower():
            continue
        try:
            soup = BeautifulSoup(text, 'html.parser')
            thead = soup.find('thead')
            if not thead:
                continue
            rows: list[MappedRow] = []
            tbody = soup.find('tbody')
            if tbody:
                for tr in tbody.find_all('tr'):
                    cells = tr.find_all('td')
                    if not cells:
                        continue
                    cell_parts = []
                    for cell in cells:
                        raw = str(cell)
                        parts = [s.strip() for s in re.split(r'<br\s*/?>', raw, flags=re.I) if s.strip()]
                        cleaned = [re.sub(r'<[^>]+>', '', p).strip() for p in parts]
                        cleaned = [p for p in cleaned if p]
                        cell_parts.append(cleaned)
                    max_rows = max((len(p) for p in cell_parts), default=1)
                    for r in range(max_rows):
                        desc = cell_parts[0][r] if cell_parts and r < len(cell_parts[0]) else ''
                        amt = cell_parts[1][r] if len(cell_parts) > 1 and r < len(cell_parts[1]) else ''
                        if desc or amt:
                            rows.append(MappedRow(row_index=len(rows), description=desc, amount=amt, confidence='medium'))
            total = None
            tfoot = soup.find('tfoot')
            if tfoot:
                tfoot_text = tfoot.get_text().strip()
                if tfoot_text:
                    m = re.search(r'(?:TOTAL|Subtotal)[:\s]*[\$₹]?\s*([\d,\.]+)', tfoot_text, re.I)
                    if m:
                        amt_match = re.search(r'[\$₹]?\s*[\d,\.]+', tfoot_text)
                        total = amt_match.group().strip() if amt_match else m.group(1)
            if rows:
                return block.block_id, rows, total
        except Exception:
            continue
    return '', [], None


def should_skip_translation(raw_text: str, status: str) -> SkipResult:
    if status == 'left_blank':
        return SkipResult(skip=True, reason='left_blank')
    if status != 'matched':
        return SkipResult(skip=True, reason='unmatched')
    text = raw_text.strip()
    if re.match(r'^[\d\s.,\-/()$%+]+$', text):
        return SkipResult(skip=True, reason='numbers_only')
    if _is_english(text):
        return SkipResult(skip=True, reason='already_english')
    return SkipResult(skip=False)


def map_fields(
    template: TemplateEntry,
    blocks: list[ExtractedBlock],
    source_language: str,
) -> MappingResult:
    used_block_ids: set[str] = set()
    mapped_fields: list = []
    has_bboxes = any(b.bbox_relative is not None for b in blocks)

    if has_bboxes:
        text_fields = [f for f in template.fields if f.field_type == 'text']
        for field in text_fields:
            available = [b for b in blocks if b.block_id not in used_block_ids and b.bbox_relative]
            best_block = None
            best_score = float('inf')
            for block in available:
                score = (
                    abs(field.bbox_relative.top - block.bbox_relative.top) * 3 +
                    abs(field.bbox_relative.left - block.bbox_relative.left)
                )
                if score < best_score:
                    best_score = score
                    best_block = block
            if best_block is None:
                mapped_fields.append(MappedField(field_id=field.field_id, raw_text='', confidence='n/a', status='unmatched'))
                continue
            if _is_placeholder(best_block.text):
                used_block_ids.add(best_block.block_id)
                mapped_fields.append(MappedField(field_id=field.field_id, raw_text=best_block.text, confidence='n/a', status='left_blank'))
                continue
            confidence = 'high' if best_score < 0.045 else 'medium' if best_score < 0.13 else 'low'
            used_block_ids.add(best_block.block_id)
            mapped_fields.append(MappedField(field_id=field.field_id, raw_text=best_block.text, confidence=confidence, status='matched'))
        unmatched = [b for b in blocks if b.block_id not in used_block_ids]
        return MappingResult(template_id=template.template_id, source_language=source_language, fields=mapped_fields, unmatched_extracted_blocks=unmatched)

    repeating_fields = [f for f in template.fields if f.field_type == 'repeating_row']
    for field in repeating_fields:
        block_id, rows, total = detect_repeating_rows_from_html(blocks, [], 0)
        if rows:
            used_block_ids.add(block_id)
            mapped_fields.append(MappedRepeatingField(field_id=field.field_id, status='matched', rows=rows))
        else:
            mapped_fields.append(MappedRepeatingField(field_id=field.field_id, status='unmatched', rows=[]))

    atomic_values = _parse_blocks_to_values(blocks)
    available_values = [v for v in atomic_values if v['parent_block_id'] not in used_block_ids]

    text_fields = [f for f in template.fields if f.field_type == 'text']
    used_indices: set[int] = set()

    for field in text_fields:
        best_idx = -1
        best_combined = -1.0
        for i, v in enumerate(available_values):
            if i in used_indices:
                continue
            order_dist = abs(field.order_index - v['reading_order'])
            order_score = 1.0 / (1.0 + order_dist)
            c_score = content_score(field.field_id, v['text'])
            combined = order_score * 0.5 + c_score * 0.5
            if combined > best_combined:
                best_combined = combined
                best_idx = i
        if best_idx == -1:
            mapped_fields.append(MappedField(field_id=field.field_id, raw_text='', confidence='n/a', status='unmatched'))
            continue
        chosen = available_values[best_idx]
        used_indices.add(best_idx)
        if _is_placeholder(chosen['text']):
            mapped_fields.append(MappedField(field_id=field.field_id, raw_text=chosen['text'], confidence='n/a', status='left_blank'))
            continue
        order_dist = abs(field.order_index - chosen['reading_order'])
        confidence = 'high' if order_dist <= 0.5 else 'medium' if order_dist <= 2 else 'low'
        mapped_fields.append(MappedField(field_id=field.field_id, raw_text=chosen['text'], confidence=confidence, status='matched'))

    unmatched = [b for b in blocks if b.block_id not in used_block_ids]
    return MappingResult(template_id=template.template_id, source_language=source_language, fields=mapped_fields, unmatched_extracted_blocks=unmatched)


def _parse_blocks_to_values(blocks) -> list[dict]:
    values = []
    for block in blocks:
        text = block.text.strip() if hasattr(block, 'text') else ''
        if not text:
            continue
        if text.startswith('<'):
            try:
                soup = BeautifulSoup(text, 'html.parser')
                cell_idx = 0
                for row in soup.find_all('tr'):
                    for cell in row.find_all('td'):
                        raw = cell.get_text().strip()
                        if not raw:
                            continue
                        parts = [p.strip() for p in re.split(r'<br\s*/?>', raw, flags=re.I) if p.strip()]
                        for part in parts:
                            values.append({
                                'text': part,
                                'reading_order': block.reading_order + (cell_idx * 0.001),
                                'parent_block_id': block.block_id,
                            })
                            cell_idx += 1
                continue
            except Exception:
                pass
        lines = [l.strip() for l in text.split('\n') if l.strip()]
        for k, line in enumerate(lines):
            values.append({
                'text': line,
                'reading_order': block.reading_order + (k * 0.01),
                'parent_block_id': block.block_id,
            })
    return values
