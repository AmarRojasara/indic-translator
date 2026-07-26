"""
DOCX template parser — converts DOCX to faithful HTML preserving ALL formatting.
Ported from original IndicTranslator server.py _enrich_docx_html (~580 lines).
Uses mammoth for base conversion, python-docx for DOCX XML access, and BeautifulSoup.
"""
from __future__ import annotations
import os
import re
import json
import time
import hashlib
import base64
from collections import defaultdict
from html import escape as html_escape

import mammoth
from bs4 import BeautifulSoup
from docx import Document
from docx.oxml.ns import qn
from ..config import PARSED_DOCS_DIR, TEMPLATES_DIR


TWIPS_TO_PX = 96.0 / 1440.0
BORDER_SZ_TO_PX = 1.333 / 8.0
ALIGN_MAP = {1: 'center', 2: 'right', 3: 'justify'}
VALIGN_MAP = {'top': 'top', 'center': 'middle', 'bottom': 'bottom'}


def _parsed_doc_path(template_name: str) -> str:
    key = hashlib.md5(template_name.encode()).hexdigest()[:8]
    return os.path.join(PARSED_DOCS_DIR, f"{key}.json")


def parse_docx_structure(docx_path: str, template_name: str) -> dict:
    cached_path = _parsed_doc_path(template_name)
    if os.path.exists(cached_path):
        with open(cached_path, 'r', encoding='utf-8') as f:
            return json.load(f)

    t0 = time.time()

    def convert_image(image):
        with image.open() as img_bytes:
            encoded = base64.b64encode(img_bytes.read()).decode()
        return {'src': f'data:{image.content_type};base64,{encoded}'}

    with open(docx_path, 'rb') as f:
        result = mammoth.convert_to_html(
            f,
            convert_image=mammoth.images.img_element(convert_image)
        )

    html = _enrich_docx_html(result.value, docx_path)
    html = _inject_empty_paras_and_pagebreaks(html, docx_path)

    elapsed = (time.time() - t0) * 1000

    parsed = {
        "id": hashlib.md5(template_name.encode()).hexdigest()[:8],
        "template_name": template_name,
        "html": html,
        "title": template_name.replace('.docx', '').replace('.pdf', ''),
        "parsed_at": int(time.time()),
    }

    os.makedirs(PARSED_DOCS_DIR, exist_ok=True)
    with open(cached_path, 'w', encoding='utf-8') as f:
        json.dump(parsed, f, ensure_ascii=False)

    return parsed


def _enrich_docx_html(html, doc_path):
    doc = Document(doc_path)
    soup = BeautifulSoup(html, 'html.parser')

    def _get_run_font_name(run):
        rPr = run._r.find(qn('w:rPr'))
        if rPr is not None:
            rFonts = rPr.find(qn('w:rFonts'))
            if rFonts is not None:
                name = (rFonts.get(qn('w:ascii')) or
                        rFonts.get(qn('w:hAnsi')) or
                        rFonts.get(qn('w:asciiTheme')))
                if name and not name.startswith('minor') and not name.startswith('major'):
                    return name
        return run.font.name or None

    def _get_run_size_pt(run):
        rPr = run._r.find(qn('w:rPr'))
        if rPr is not None:
            sz = rPr.find(qn('w:sz'))
            if sz is not None:
                val = sz.get(qn('w:val'))
                if val:
                    return int(val) // 2
        if run.font.size:
            return int(run.font.size / 12700)
        return None

    _default_font_name = None
    _default_font_size_pt = None
    _style_font_map = {}
    try:
        _styles_elem = doc.part.styles._element
        _docDef = _styles_elem.find('.//' + qn('w:rPrDefault'))
        if _docDef is not None:
            _rFonts = _docDef.find('.//' + qn('w:rFonts'))
            if _rFonts is not None:
                _default_font_name = (_rFonts.get(qn('w:ascii')) or
                                      _rFonts.get(qn('w:hAnsi')))
            _sz = _docDef.find('.//' + qn('w:sz'))
            if _sz is not None:
                _val = _sz.get(qn('w:val'))
                if _val:
                    _default_font_size_pt = int(_val) // 2
        for _style in doc.styles:
            _sid = _style.element.get(qn('w:styleId'))
            if not _sid:
                continue
            _srPr = _style.element.find('.//' + qn('w:rPr'))
            if _srPr is None:
                continue
            _srf = _srPr.find(qn('w:rFonts'))
            _ssz = _srPr.find(qn('w:sz'))
            _scol = _srPr.find(qn('w:color'))
            _sb = _srPr.find(qn('w:b'))
            entry = {}
            if _srf is not None:
                fn = _srf.get(qn('w:ascii')) or _srf.get(qn('w:hAnsi'))
                if fn:
                    entry['font'] = fn
            if _ssz is not None:
                sv = _ssz.get(qn('w:val'))
                if sv:
                    entry['size_pt'] = int(sv) // 2
            if _scol is not None:
                cv = _scol.get(qn('w:val'))
                if cv and cv != 'auto':
                    entry['color'] = cv
            if _sb is not None:
                entry['bold'] = True
            if entry:
                _style_font_map[_sid] = entry
    except Exception:
        pass

    def _build_run_span(run, style_entry=None):
        text = run.text
        if not text:
            return ''
        escaped = html_escape(text).replace('\n', '<br>')
        styles = []
        sz = _get_run_size_pt(run)
        if sz:
            styles.append(f'font-size:{sz}pt')
        elif style_entry and 'size_pt' in style_entry:
            styles.append(f'font-size:{style_entry["size_pt"]}pt')
        elif _default_font_size_pt:
            styles.append(f'font-size:{_default_font_size_pt}pt')
        fn = _get_run_font_name(run)
        if fn:
            styles.append(f"font-family:'{fn}'")
        elif style_entry and 'font' in style_entry:
            styles.append(f"font-family:'{style_entry['font']}'")
        elif _default_font_name:
            styles.append(f"font-family:'{_default_font_name}'")
        if run.font.color and run.font.color.rgb:
            styles.append(f'color:#{run.font.color.rgb}')
        elif style_entry and 'color' in style_entry:
            styles.append(f'color:#{style_entry["color"]}')
        if run.bold or (style_entry and style_entry.get('bold')):
            styles.append('font-weight:bold')
        if run.italic:
            styles.append('font-style:italic')
        decorations = []
        if run.underline:
            decorations.append('underline')
        if run.font.strike:
            decorations.append('line-through')
        if decorations:
            styles.append(f"text-decoration:{' '.join(decorations)}")
        if run.font.highlight_color:
            hl_map = {
                1: '#FFFF00', 2: '#00FF00', 3: '#00FFFF', 4: '#FF00FF',
                5: '#0000FF', 6: '#FF0000', 7: '#00008B', 8: '#008080',
                9: '#008000', 10: '#800080', 11: '#800000', 12: '#808000',
                13: '#808080', 14: '#C0C0C0', 15: '#000000', 16: '#FFFFFF',
            }
            hl_val = run.font.highlight_color
            if hasattr(hl_val, 'value'):
                hl_val = hl_val.value
            hl_color = hl_map.get(hl_val)
            if hl_color:
                styles.append(f'background-color:{hl_color}')
        if styles:
            return f'<span style="{";".join(styles)}">{escaped}</span>'
        return escaped

    def _build_para_inner_html(docx_para, style_entry=None):
        parts = []
        for run in docx_para.runs:
            html_part = _build_run_span(run, style_entry=style_entry)
            if html_part:
                parts.append(html_part)
        return ''.join(parts) if parts else None

    def _parse_border_element(b):
        if b is None:
            return None
        val = b.get(qn('w:val'), 'nil')
        if not val or val == 'nil' or val == 'none':
            return None
        color = b.get(qn('w:color'), '000000') or '000000'
        if color == 'auto':
            color = '000000'
        sz = b.get(qn('w:sz'), '4')
        try:
            px = max(1, round(float(sz) * BORDER_SZ_TO_PX))
        except (ValueError, TypeError):
            px = 1
        style_map = {
            'single': 'solid', 'thick': 'solid', 'double': 'double',
            'dotted': 'dotted', 'dashed': 'dashed', 'dashSmallGap': 'dashed',
            'dashDotStroked': 'dashed', 'threeDEmboss': 'ridge',
            'threeDEngrave': 'groove', 'outset': 'outset', 'inset': 'inset',
        }
        css_style = style_map.get(val, 'solid')
        return f'{px}px {css_style} #{color}'

    def _get_table_default_borders(tbl):
        tblPr = tbl.find(qn('w:tblPr'))
        if tblPr is None:
            return {}
        tblBorders = tblPr.find(qn('w:tblBorders'))
        if tblBorders is None:
            return {}
        defaults = {}
        for side in ['top', 'bottom', 'left', 'right', 'insideH', 'insideV']:
            b = tblBorders.find(qn(f'w:{side}'))
            css = _parse_border_element(b)
            if css:
                defaults[side] = css
        return defaults

    def _get_cell_margins(tcPr):
        if tcPr is None:
            return None
        tcMar = tcPr.find(qn('w:tcMar'))
        if tcMar is None:
            return None
        margins = {}
        for side in ['top', 'bottom', 'left', 'right']:
            tag = 'start' if side == 'left' else ('end' if side == 'right' else side)
            el = tcMar.find(qn(f'w:{tag}'))
            if el is None:
                el = tcMar.find(qn(f'w:{side}'))
            if el is not None:
                w = el.get(qn('w:w'), '0')
                try:
                    margins[side] = max(0, round(float(w) * TWIPS_TO_PX))
                except (ValueError, TypeError):
                    pass
        return margins if margins else None

    for table_tag, docx_table in zip(soup.find_all('table'), doc.tables):
        tbl = docx_table._tbl
        tbl_borders = _get_table_default_borders(tbl)

        if not tbl_borders:
            tblPr = tbl.find(qn('w:tblPr'))
            has_tblStyle = tblPr is not None and tblPr.find(qn('w:tblStyle')) is not None
            cells_with_explicit_borders = 0
            for _r in docx_table.rows:
                for _c in _r.cells:
                    _tcPr = _c._tc.find(qn('w:tcPr'))
                    if _tcPr is not None:
                        _tcB = _tcPr.find(qn('w:tcBorders'))
                        if _tcB is not None and len(list(_tcB)) > 0:
                            cells_with_explicit_borders += 1
            if has_tblStyle or cells_with_explicit_borders == 0:
                default_border = '1px solid #000'
                tbl_borders = {
                    'top': default_border, 'bottom': default_border,
                    'left': default_border, 'right': default_border,
                    'insideH': default_border, 'insideV': default_border,
                }

        tblGrid = tbl.find(qn('w:tblGrid'))
        col_widths_px = []
        if tblGrid is not None:
            for c in tblGrid.findall(qn('w:gridCol')):
                w = float(c.get(qn('w:w'), 0))
                col_widths_px.append(round(w * TWIPS_TO_PX))

        total_px = sum(col_widths_px)
        if total_px > 0:
            table_tag['style'] = f'width:{total_px}px;border-collapse:collapse;table-layout:fixed;'
        else:
            table_tag['style'] = 'border-collapse:collapse;width:100%;'

        for cg in table_tag.find_all('colgroup'):
            cg.decompose()

        html_rows = table_tag.find_all('tr')
        docx_rows = docx_table.rows
        num_rows = len(docx_rows)

        for row_idx, (html_row, docx_row) in enumerate(zip(html_rows, docx_rows)):
            trPr = docx_row._tr.find(qn('w:trPr'))
            if trPr is not None:
                trHeight = trPr.find(qn('w:trHeight'))
                if trHeight is not None:
                    rh = trHeight.get(qn('w:val'), '0')
                    try:
                        rh_px = max(0, round(float(rh) * TWIPS_TO_PX))
                        if rh_px > 0:
                            html_row['style'] = f'height:{rh_px}px;'
                    except (ValueError, TypeError):
                        pass

            html_cells = html_row.find_all(['td', 'th'])
            seen, unique_cells = set(), []
            for cell in docx_row.cells:
                cid = id(cell._tc)
                if cid not in seen:
                    seen.add(cid)
                    unique_cells.append(cell)

            col_idx = 0
            for html_cell, docx_cell in zip(html_cells, unique_cells):
                tcPr = docx_cell._tc.find(qn('w:tcPr'))
                styles = {}

                colspan = 1
                if tcPr is not None:
                    cs_el = tcPr.find(qn('w:gridSpan'))
                    if cs_el is not None:
                        try:
                            colspan = int(cs_el.get(qn('w:val'), 1))
                        except (ValueError, TypeError):
                            colspan = 1

                if col_widths_px:
                    end_col = min(col_idx + colspan, len(col_widths_px))
                    cell_width = sum(col_widths_px[col_idx:end_col])
                    if cell_width > 0:
                        styles['width'] = f'{cell_width}px'
                        styles['min-width'] = f'{cell_width}px'

                shd = tcPr.find(qn('w:shd')) if tcPr is not None else None
                fill = shd.get(qn('w:fill')) if shd is not None else None
                if fill and fill.lower() not in ('auto', 'ffffff', ''):
                    styles['background-color'] = f'#{fill}'

                tcBorders = tcPr.find(qn('w:tcBorders')) if tcPr is not None else None
                is_first_row = (row_idx == 0)
                is_last_row = (row_idx == num_rows - 1)
                is_first_col = (col_idx == 0)
                is_last_col = (col_idx + colspan >= len(col_widths_px)) if col_widths_px else False

                for side, css_prop in [('top', 'border-top'), ('bottom', 'border-bottom'),
                                       ('left', 'border-left'), ('right', 'border-right')]:
                    css_val = None
                    if tcBorders is not None:
                        b = tcBorders.find(qn(f'w:{side}'))
                        css_val = _parse_border_element(b)
                    if css_val is None:
                        if side == 'top':
                            if is_first_row and 'top' in tbl_borders:
                                css_val = tbl_borders['top']
                            elif not is_first_row and 'insideH' in tbl_borders:
                                css_val = tbl_borders['insideH']
                        elif side == 'bottom':
                            if is_last_row and 'bottom' in tbl_borders:
                                css_val = tbl_borders['bottom']
                            elif not is_last_row and 'insideH' in tbl_borders:
                                css_val = tbl_borders['insideH']
                        elif side == 'left':
                            if is_first_col and 'left' in tbl_borders:
                                css_val = tbl_borders['left']
                            elif not is_first_col and 'insideV' in tbl_borders:
                                css_val = tbl_borders['insideV']
                        elif side == 'right':
                            if is_last_col and 'right' in tbl_borders:
                                css_val = tbl_borders['right']
                            elif not is_last_col and 'insideV' in tbl_borders:
                                css_val = tbl_borders['insideV']
                    if css_val and css_val != 'none':
                        styles[css_prop] = css_val

                cell_margins = _get_cell_margins(tcPr)
                if cell_margins:
                    t = cell_margins.get('top', 2)
                    r = cell_margins.get('right', 5)
                    b = cell_margins.get('bottom', 2)
                    l = cell_margins.get('left', 5)
                    styles['padding'] = f'{t}px {r}px {b}px {l}px'
                else:
                    styles['padding'] = '3px 6px'

                if tcPr is not None:
                    vAlign = tcPr.find(qn('w:vAlign'))
                    if vAlign is not None:
                        va = vAlign.get(qn('w:val'), 'top')
                        styles['vertical-align'] = VALIGN_MAP.get(va, 'top')
                    else:
                        styles['vertical-align'] = 'top'
                else:
                    styles['vertical-align'] = 'top'

                sizes, fonts, colors = [], [], []
                para_aligns = []
                for para in docx_cell.paragraphs:
                    pa = None
                    if para.alignment:
                        pa = ALIGN_MAP.get(
                            para.alignment.value if hasattr(para.alignment, 'value') else para.alignment
                        )
                    para_aligns.append(pa)
                    for run in para.runs:
                        if run.text.strip():
                            sz = _get_run_size_pt(run)
                            fn = _get_run_font_name(run)
                            if sz: sizes.append(sz)
                            if fn: fonts.append(fn)
                            if run.font.color and run.font.color.rgb:
                                colors.append(str(run.font.color.rgb))
                if sizes:
                    styles['font-size'] = f'{max(sizes)}pt'
                elif _default_font_size_pt:
                    styles['font-size'] = f'{_default_font_size_pt}pt'
                if fonts:
                    styles['font-family'] = f"'{fonts[0]}'"
                elif _default_font_name:
                    styles['font-family'] = f"'{_default_font_name}'"
                if colors:
                    styles['color'] = f'#{colors[0]}'
                dominant_align = next((a for a in para_aligns if a), None)
                if dominant_align:
                    styles['text-align'] = dominant_align

                styles['overflow'] = 'hidden'

                html_cell['style'] = ';'.join(f'{k}:{v}' for k, v in styles.items())

                html_paras = html_cell.find_all('p', recursive=False)
                if not html_paras:
                    html_paras = html_cell.find_all('p')
                cell_docx_paras = docx_cell.paragraphs
                for pi, hp in enumerate(html_paras):
                    pa = para_aligns[pi] if pi < len(para_aligns) else dominant_align
                    if pa:
                        existing_p_style = hp.get('style', '')
                        pa_style = f'text-align:{pa}'
                        hp['style'] = f'{existing_p_style};{pa_style}' if existing_p_style else pa_style
                    if pi < len(cell_docx_paras):
                        run_html = _build_para_inner_html(cell_docx_paras[pi])
                        if run_html:
                            hp.clear()
                            hp.append(BeautifulSoup(run_html, 'html.parser'))

                col_idx += colspan

    docx_paragraphs = list(doc.paragraphs)
    docx_para_by_text = defaultdict(list)
    for para in docx_paragraphs:
        key = ' '.join(para.text.split()).lower()
        if key:
            docx_para_by_text[key].append(para)
    docx_para_usage = defaultdict(int)

    html_top_elements = []
    for el in soup.find_all(['p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li']):
        if el.find_parent('table'):
            continue
        html_top_elements.append(el)

    def _find_docx_para(html_el):
        key = ' '.join(html_el.get_text().split()).lower()
        if not key:
            return None
        candidates = docx_para_by_text.get(key, [])
        idx = docx_para_usage[key]
        if idx < len(candidates):
            docx_para_usage[key] += 1
            return candidates[idx]
        return None

    for html_el in html_top_elements:
        docx_para = _find_docx_para(html_el)
        if docx_para is None:
            continue
        para_styles = {}

        pPr_el = docx_para._p.find(qn('w:pPr'))
        pSt_el = pPr_el.find(qn('w:pStyle')) if pPr_el is not None else None
        para_style_id = pSt_el.get(qn('w:val')) if pSt_el is not None else None
        style_entry = _style_font_map.get(para_style_id) if para_style_id else None

        para_sizes, para_fonts, para_colors = [], [], []
        for run in docx_para.runs:
            if run.text.strip():
                sz = _get_run_size_pt(run)
                fn = _get_run_font_name(run)
                if sz: para_sizes.append(sz)
                if fn: para_fonts.append(fn)
                if run.font.color and run.font.color.rgb:
                    para_colors.append(str(run.font.color.rgb))

        if para_sizes:
            para_styles['font-size'] = f'{max(para_sizes)}pt'
        elif style_entry and 'size_pt' in style_entry:
            para_styles['font-size'] = f'{style_entry["size_pt"]}pt'
        elif _default_font_size_pt:
            para_styles['font-size'] = f'{_default_font_size_pt}pt'

        if para_fonts:
            para_styles['font-family'] = f"'{para_fonts[0]}'"
        elif style_entry and 'font' in style_entry:
            para_styles['font-family'] = f"'{style_entry['font']}'"
        elif _default_font_name:
            para_styles['font-family'] = f"'{_default_font_name}'"

        if para_colors:
            para_styles['color'] = f'#{para_colors[0]}'
        elif style_entry and 'color' in style_entry:
            para_styles['color'] = f'#{style_entry["color"]}'

        if style_entry and style_entry.get('bold'):
            para_styles['font-weight'] = 'bold'

        pf = docx_para.paragraph_format
        if pf.space_before is not None:
            sp_before = round(pf.space_before / 12700)
            if sp_before > 0:
                para_styles['margin-top'] = f'{sp_before}pt'
        if pf.space_after is not None:
            sp_after = round(pf.space_after / 12700)
            if sp_after > 0:
                para_styles['margin-bottom'] = f'{sp_after}pt'
        if pf.line_spacing is not None:
            ls = pf.line_spacing
            if isinstance(ls, float):
                para_styles['line-height'] = f'{ls}'
            elif isinstance(ls, int):
                para_styles['line-height'] = f'{round(ls / 12700)}pt'
        if pf.left_indent is not None:
            li = round(pf.left_indent / 12700)
            if li > 0:
                para_styles['margin-left'] = f'{li}pt'
        if pf.first_line_indent is not None:
            fli = round(pf.first_line_indent / 12700)
            if fli > 0:
                para_styles['text-indent'] = f'{fli}pt'
        if docx_para.alignment is not None:
            a = ALIGN_MAP.get(
                docx_para.alignment.value if hasattr(docx_para.alignment, 'value') else docx_para.alignment
            )
            if a:
                para_styles['text-align'] = a

        if para_styles:
            existing = html_el.get('style', '')
            new_style = ';'.join(f'{k}:{v}' for k, v in para_styles.items())
            html_el['style'] = f'{existing};{new_style}' if existing else new_style

        run_html = _build_para_inner_html(docx_para, style_entry=style_entry)
        if run_html:
            html_el.clear()
            html_el.append(BeautifulSoup(run_html, 'html.parser'))

    return str(soup)


def _inject_empty_paras_and_pagebreaks(html, doc_path):
    from lxml import etree
    import zipfile

    W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
    TWIPS_TO_PT = 1.0 / 20.0

    def _w(tag): return f'{{{W}}}{tag}'

    with zipfile.ZipFile(doc_path) as z:
        body_xml = z.read('word/document.xml')
    root = etree.fromstring(body_xml)
    body = root.find(f'.//{_w("body")}')
    if body is None:
        return html

    soup = BeautifulSoup(html, 'html.parser')
    body_children = list(body)
    existing_elements = [el for el in soup.contents if hasattr(el, 'name') and el.name]

    new_parts = []
    existing_idx = 0

    for elem in body_children:
        local = etree.QName(elem.tag).localname if elem.tag != etree.Comment else None
        if local is None:
            continue

        if local == 'tbl':
            while existing_idx < len(existing_elements):
                el = existing_elements[existing_idx]
                existing_idx += 1
                if el.name == 'table':
                    new_parts.append(str(el))
                    break
            continue

        if local != 'p':
            continue

        has_page_break = False
        for br in elem.findall(f'.//{_w("br")}'):
            if br.get(_w('type')) == 'page':
                has_page_break = True
                break

        if has_page_break:
            new_parts.append('<div style="page-break-after:always;height:0;margin:0;padding:0;"></div>')
            para_text = ''.join(t.text or '' for t in elem.findall(f'.//{_w("t")}'))
            if para_text.strip() and existing_idx < len(existing_elements):
                el = existing_elements[existing_idx]
                if el.name in ('p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
                    new_parts.append(str(el))
                    existing_idx += 1
            continue

        para_text = ''.join(t.text or '' for t in elem.findall(f'.//{_w("t")}'))
        has_image = len(elem.findall('.//{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}inline')) > 0 or \
                    len(elem.findall('.//{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}anchor')) > 0

        if not para_text.strip() and not has_image:
            pPr = elem.find(_w('pPr'))
            sp_before_pt = 0
            sp_after_pt = 0
            line_height = None
            if pPr is not None:
                spacing = pPr.find(_w('spacing'))
                if spacing is not None:
                    before = spacing.get(_w('before'))
                    after = spacing.get(_w('after'))
                    line = spacing.get(_w('line'))
                    if before:
                        try: sp_before_pt = round(int(before) * TWIPS_TO_PT)
                        except: pass
                    if after:
                        try: sp_after_pt = round(int(after) * TWIPS_TO_PT)
                        except: pass
                    if line:
                        try: line_height = round(int(line) / 240, 2)
                        except: pass

            if sp_before_pt == 0 and sp_after_pt == 0 and line_height is None:
                sp_after_pt = 8

            style_parts = ['margin:0', 'padding:0']
            if sp_before_pt: style_parts.append(f'margin-top:{sp_before_pt}pt')
            if sp_after_pt: style_parts.append(f'margin-bottom:{sp_after_pt}pt')
            if line_height: style_parts.append(f'line-height:{line_height}')
            else: style_parts.append('line-height:1.15')
            new_parts.append(f'<p style="{";".join(style_parts)}">&nbsp;</p>')
        else:
            if existing_idx < len(existing_elements):
                el = existing_elements[existing_idx]
                if el.name in ('p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ul', 'ol', 'li'):
                    new_parts.append(str(el))
                    existing_idx += 1

    while existing_idx < len(existing_elements):
        el = existing_elements[existing_idx]
        new_parts.append(str(el))
        existing_idx += 1

    return '\n'.join(new_parts)


def _registry_path(template_name: str) -> str:
    key = hashlib.md5(template_name.encode()).hexdigest()[:8]
    return os.path.join(PARSED_DOCS_DIR, f"{key}_registry.json")


def generate_template_registry(docx_path: str, template_name: str):
    """Auto-generate a TemplateRegistry from a DOCX file.

    Walks the DOCX XML to find every [placeholder], computes its relative bbox,
    records surrounding anchor text (non-placeholder cells/paragraphs), and assigns
    a sequential order_index.
    """
    from ..models.schemas import TemplateFieldRegistry, TemplateRegistry, BBoxRelative
    import zipfile as _zf
    from lxml import etree as _et

    cached = _registry_path(template_name)
    if os.path.exists(cached):
        with open(cached, 'r', encoding='utf-8') as f:
            data = json.load(f)
        fields = []
        for fd in data.get('fields', []):
            bbox = None
            if fd.get('bbox_relative'):
                bbox = BBoxRelative(**fd['bbox_relative'])
            fields.append(TemplateFieldRegistry(
                placeholder_text=fd['placeholder_text'],
                field_id=fd['field_id'],
                order_index=fd['order_index'],
                html_context=fd.get('html_context', ''),
                bbox_relative=bbox,
                anchor_texts=fd.get('anchor_texts', []),
                content_hints=fd.get('content_hints', []),
                is_in_table=fd.get('is_in_table', False),
                table_index=fd.get('table_index', -1),
                row_index=fd.get('row_index', -1),
                col_index=fd.get('col_index', -1),
            ))
        return TemplateRegistry(
            template_id=data.get('template_id', ''),
            template_name=data.get('template_name', template_name),
            fields=fields,
            total_placeholders=data.get('total_placeholders', len(fields)),
            generated_at=data.get('generated_at', 0),
        )

    W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'

    def _w(t):
        return '{' + W + '}' + t

    fields = []
    order_idx = 0

    try:
        with _zf.ZipFile(docx_path) as z:
            doc_xml = z.read('word/document.xml')
        root = _et.fromstring(doc_xml)
        body = root.find('.//' + _w('body'))
        if body is None:
            return TemplateRegistry(template_id='', template_name=template_name)

        sectPr = body.find(_w('sectPr'))
        pg_sz = sectPr.find(_w('pgSz')) if sectPr is not None else None
        pg_w = float(pg_sz.get(_w('w'), 12240)) if pg_sz is not None else 12240
        pg_h = float(pg_sz.get(_w('h'), 15840)) if pg_sz is not None else 15840
        pgMar = sectPr.find(_w('pgMar')) if sectPr is not None else None
        margin_left = float(pgMar.get(_w('left'), 1800)) if pgMar is not None else 1800
        margin_top = float(pgMar.get(_w('top'), 1440)) if pgMar is not None else 1440
        margin_right = float(pgMar.get(_w('right'), 1800)) if pgMar is not None else 1800
        content_w = pg_w - margin_left - margin_right

        TWIPS_PER_LINE = 240
        y_cursor = margin_top

        def _get_cell_anchors(tc):
            """Get non-placeholder text from sibling cells in the same row."""
            anchors = []
            parent_tr = tc.getparent()
            if parent_tr is None:
                return anchors
            for sibling_tc in parent_tr.findall(_w('tc')):
                if sibling_tc is tc:
                    continue
                t_texts = [t.text or '' for t in sibling_tc.findall('.//' + _w('t'))]
                text = ''.join(t_texts).strip()
                if text and not text.startswith('['):
                    anchors.append(text)
            return anchors

        for elem in (body if body is not None else []):
            local = _et.QName(elem.tag).localname if hasattr(elem, 'tag') else None

            if local == 'p':
                pPr = elem.find(_w('pPr'))
                spacing = pPr.find(_w('spacing')) if pPr is not None else None
                before = float(spacing.get(_w('before'), 0)) if spacing is not None else 0
                after = float(spacing.get(_w('after'), 0)) if spacing is not None else 0
                line_raw = float(spacing.get(_w('line'), 240)) if spacing is not None else 240
                line_twips = (line_raw / 240.0) * TWIPS_PER_LINE

                ind = pPr.find(_w('ind')) if pPr is not None else None
                left_ind = float(ind.get(_w('left'), 0)) if ind is not None else 0
                rel_x = (margin_left + left_ind + content_w * 0.1) / pg_w

                y_mid = y_cursor + before + line_twips / 2
                t_texts = [t.text or '' for t in elem.findall('.//' + _w('t'))]
                para_text = ''.join(t_texts).strip()

                if para_text.startswith('['):
                    bbox = BBoxRelative(
                        left=min(1.0, rel_x),
                        top=min(1.0, y_mid / pg_h),
                        width=0.3,
                        height=0.02,
                    )
                    # Get anchor from surrounding paragraphs
                    anchor_texts = []
                    prev = elem.getprevious()
                    if prev is not None:
                        prev_texts = [t.text or '' for t in prev.findall('.//' + _w('t'))]
                        prev_text = ''.join(prev_texts).strip()
                        if prev_text and not prev_text.startswith('['):
                            anchor_texts.append(prev_text)

                    fields.append(TemplateFieldRegistry(
                        placeholder_text=para_text,
                        field_id=_placeholder_to_field_id(para_text),
                        order_index=order_idx,
                        html_context='paragraph',
                        bbox_relative=bbox,
                        anchor_texts=anchor_texts,
                        is_in_table=False,
                    ))
                    order_idx += 1

                y_cursor += before + line_twips + after

            elif local == 'tbl':
                rows = elem.findall(_w('tr'))
                tbl_idx = len([f for f in fields if f.is_in_table])

                def _row_h(tr):
                    trPr = tr.find(_w('trPr'))
                    trH = trPr.find(_w('trHeight')) if trPr is not None else None
                    if trH is not None:
                        v = trH.get(_w('val'))
                        if v:
                            return float(v)
                    return TWIPS_PER_LINE * 1.5

                tbl_grid = elem.find(_w('tblGrid'))
                grid_cols = tbl_grid.findall(_w('gridCol')) if tbl_grid is not None else []
                col_widths = [float(gc.get(_w('w'), content_w / max(1, len(grid_cols)))) for gc in grid_cols]

                row_y = y_cursor
                for ri2, row in enumerate(rows):
                    rh = _row_h(row)
                    cells2 = row.findall(_w('tc'))
                    x_cursor = margin_left
                    for ci2, tc in enumerate(cells2):
                        cw = col_widths[ci2] if ci2 < len(col_widths) else content_w
                        t_texts2 = [t.text or '' for t in tc.findall('.//' + _w('t'))]
                        ct = ''.join(t_texts2).strip()
                        if ct.startswith('['):
                            bbox = BBoxRelative(
                                left=min(1.0, (x_cursor + cw / 2) / pg_w),
                                top=min(1.0, (row_y + rh / 2) / pg_h),
                                width=min(0.5, cw / pg_w),
                                height=min(0.05, rh / pg_h),
                            )
                            anchor_texts = _get_cell_anchors(tc)
                            fields.append(TemplateFieldRegistry(
                                placeholder_text=ct,
                                field_id=_placeholder_to_field_id(ct),
                                order_index=order_idx,
                                html_context=f'table[{tbl_idx}].row[{ri2}].col[{ci2}]',
                                bbox_relative=bbox,
                                anchor_texts=anchor_texts,
                                is_in_table=True,
                                table_index=tbl_idx,
                                row_index=ri2,
                                col_index=ci2,
                            ))
                            order_idx += 1
                        x_cursor += cw
                    row_y += rh
                y_cursor = row_y

    except Exception:
        pass

    registry = TemplateRegistry(
        template_id=hashlib.md5(template_name.encode()).hexdigest()[:8],
        template_name=template_name,
        fields=fields,
        total_placeholders=len(fields),
        generated_at=time.time(),
    )

    # Cache the registry
    os.makedirs(PARSED_DOCS_DIR, exist_ok=True)
    cache_data = {
        'template_id': registry.template_id,
        'template_name': registry.template_name,
        'total_placeholders': registry.total_placeholders,
        'generated_at': registry.generated_at,
        'fields': [],
    }
    for f in fields:
        fd = {
            'placeholder_text': f.placeholder_text,
            'field_id': f.field_id,
            'order_index': f.order_index,
            'html_context': f.html_context,
            'anchor_texts': f.anchor_texts,
            'content_hints': f.content_hints,
            'is_in_table': f.is_in_table,
            'table_index': f.table_index,
            'row_index': f.row_index,
            'col_index': f.col_index,
        }
        if f.bbox_relative:
            fd['bbox_relative'] = {
                'left': f.bbox_relative.left,
                'top': f.bbox_relative.top,
                'width': f.bbox_relative.width,
                'height': f.bbox_relative.height,
            }
        cache_data['fields'].append(fd)

    with open(cached, 'w', encoding='utf-8') as f:
        json.dump(cache_data, f, ensure_ascii=False)

    return registry


def _placeholder_to_field_id(placeholder_text: str) -> str:
    """Convert [Some Field Name] to a snake_case field_id."""
    inner = placeholder_text.strip('[] ')
    inner = inner.lower()
    inner = re.sub(r'[^a-z0-9\s]', '', inner)
    field_id = '_'.join(inner.split())
    return field_id or 'unknown_field'


def list_templates() -> list[dict]:
    templates = []
    if not os.path.exists(TEMPLATES_DIR):
        return templates
    for name in sorted(os.listdir(TEMPLATES_DIR)):
        if name.startswith('.') or name.endswith(('.json', '.py')):
            continue
        display_name = name
        if name.endswith('.docx'):
            display_name = name[:-5]
        elif name.endswith('.pdf'):
            display_name = name[:-4]
        templates.append({"name": name, "display_name": display_name})
    return templates


def get_template_path(template_name: str) -> str:
    return os.path.join(TEMPLATES_DIR, template_name)


def save_template(file_bytes: bytes, filename: str) -> dict:
    os.makedirs(TEMPLATES_DIR, exist_ok=True)
    path = os.path.join(TEMPLATES_DIR, filename)
    with open(path, 'wb') as f:
        f.write(file_bytes)
    display_name = filename
    if filename.endswith('.docx'):
        display_name = filename[:-5]
    elif filename.endswith('.pdf'):
        display_name = name[:-4]
    return {"name": filename, "display_name": display_name}


def delete_template(template_name: str) -> bool:
    path = os.path.join(TEMPLATES_DIR, template_name)
    if os.path.exists(path):
        os.remove(path)
        cached = _parsed_doc_path(template_name)
        if os.path.exists(cached):
            os.remove(cached)
        return True
    return False


def get_template_html(template_name: str) -> str:
    template_path = get_template_path(template_name)
    if not os.path.exists(template_path):
        raise FileNotFoundError(f"Template not found: {template_name}")
    parsed = parse_docx_structure(template_path, template_name)
    return parsed["html"]
