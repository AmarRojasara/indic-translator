"""
Export service — HTML to PDF (Puppeteer primary, WeasyPrint fallback),
HTML to DOCX via LibreOffice headless (primary) with template style transplant,
fallback to python-docx conversion.
"""
from __future__ import annotations
import io
import os
import re
import subprocess
import tempfile
import glob as _glob
from bs4 import BeautifulSoup
from docx import Document
from docx.shared import Pt, Emu, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from ..config import OUTPUT_DIR, TEMPLATES_DIR


EMU_TO_MM = 1.0 / 36000.0

_SYSTEM_FONTS = {
    'arial', 'calibri', 'times new roman', 'courier new',
    'georgia', 'verdana', 'helvetica', 'tahoma', 'trebuchet ms',
}

_INDIC_FONT_MAP = {
    'devanagari': ('Noto Sans Devanagari', 'U+0900-097F, U+200C-200D, U+20A8, U+20B9, U+25CC, U+A8E0-A8FB'),
    'bengali':    ('Noto Sans Bengali',    'U+0980-09FF'),
    'gurmukhi':   ('Noto Sans Gurmukhi',   'U+0A00-0A7F'),
    'gujarati':   ('Noto Sans Gujarati',   'U+0A80-0AFF'),
    'odia':       ('Noto Sans Oriya',      'U+0B00-0B7F'),
    'tamil':      ('Noto Sans Tamil',      'U+0B80-0BFF'),
    'telugu':     ('Noto Sans Telugu',     'U+0C00-0C7F'),
    'kannada':    ('Noto Sans Kannada',    'U+0C80-0CFF'),
    'malayalam':  ('Noto Sans Malayalam',  'U+0D00-0D7F'),
    'arabic':     ('Noto Nastaliq Urdu',   'U+0600-06FF, U+0750-077F, U+FB50-FDFF, U+FE70-FEFF'),
}


def _get_template_page_info(template_name: str) -> dict:
    """Extract page dimensions, margins, fonts, and footer HTML from DOCX template."""
    defaults = {
        'width_mm': 210, 'height_mm': 297,
        'margin_top_mm': 25.4, 'margin_bottom_mm': 25.4,
        'margin_left_mm': 25.4, 'margin_right_mm': 25.4,
        'content_width_mm': 159.2,
        'fonts': set(),
        'body_font': 'Calibri',
        'footer_html': '',
    }
    if not template_name:
        return defaults
    template_path = os.path.join(TEMPLATES_DIR, template_name)
    if not os.path.exists(template_path):
        return defaults
    try:
        doc = Document(template_path)
        sec = doc.sections[0]
        w = round(sec.page_width * EMU_TO_MM, 1) if sec.page_width else 210
        h = round(sec.page_height * EMU_TO_MM, 1) if sec.page_height else 297
        mt = round(sec.top_margin * EMU_TO_MM, 1) if sec.top_margin else 25.4
        mb = round(sec.bottom_margin * EMU_TO_MM, 1) if sec.bottom_margin else 25.4
        ml = round(sec.left_margin * EMU_TO_MM, 1) if sec.left_margin else 25.4
        mr = round(sec.right_margin * EMU_TO_MM, 1) if sec.right_margin else 25.4
        content_w = round(w - ml - mr, 1)

        fonts = set()
        for style in doc.styles:
            rPr = style.element.find('.//' + qn('w:rFonts'))
            if rPr is not None:
                for attr in ('w:ascii', 'w:hAnsi', 'w:cs', 'w:eastAsia'):
                    v = rPr.get(qn(attr))
                    if v and v.lower() not in _SYSTEM_FONTS and not v.startswith('minor') and not v.startswith('major'):
                        fonts.add(v)
        try:
            _styles_elem = doc.part.styles._element
            _docDef = _styles_elem.find('.//' + qn('w:rPrDefault'))
            if _docDef is not None:
                _rFonts = _docDef.find('.//' + qn('w:rFonts'))
                if _rFonts is not None:
                    for attr in ('w:ascii', 'w:hAnsi', 'w:cs'):
                        v = _rFonts.get(qn(attr))
                        if v and v.lower() not in _SYSTEM_FONTS:
                            fonts.add(v)
        except Exception:
            pass

        def _collect_fonts(paragraphs):
            for p in paragraphs:
                for r in p.runs:
                    if r.font.name and r.font.name.lower() not in _SYSTEM_FONTS:
                        fonts.add(r.font.name)
        _collect_fonts(doc.paragraphs)
        for tbl in doc.tables:
            for row in tbl.rows:
                for cell in row.cells:
                    _collect_fonts(cell.paragraphs)

        footer_html = ''
        try:
            import zipfile as _zf
            with _zf.ZipFile(template_path) as z:
                footer_files = [f for f in z.namelist() if f.startswith('word/footer') and f.endswith('.xml')]
                for ff in footer_files:
                    fxml = z.read(ff).decode()
                    texts = re.findall(r'<w:t[^>]*>([^<]+)</w:t>', fxml)
                    line = ' '.join(t for t in texts if t.strip())
                    if line.strip():
                        footer_html += f'<p style="text-align:center;font-size:8pt;color:#888;margin-top:4pt">{line}</p>'
        except Exception:
            pass

        body_font = 'Calibri'
        try:
            _styles_elem2 = doc.part.styles._element
            _docDef2 = _styles_elem2.find('.//' + qn('w:rPrDefault'))
            if _docDef2 is not None:
                _rFonts2 = _docDef2.find('.//' + qn('w:rFonts'))
                if _rFonts2 is not None:
                    v = _rFonts2.get(qn('w:ascii')) or _rFonts2.get(qn('w:hAnsi'))
                    if v:
                        body_font = v
        except Exception:
            pass

        return {
            'width_mm': w, 'height_mm': h,
            'margin_top_mm': mt, 'margin_bottom_mm': mb,
            'margin_left_mm': ml, 'margin_right_mm': mr,
            'content_width_mm': content_w,
            'fonts': fonts,
            'body_font': body_font,
            'footer_html': footer_html,
        }
    except Exception:
        return defaults


def _detect_indic_scripts(html: str) -> set:
    """Scan HTML text for Indic/Arabic Unicode ranges."""
    scripts = set()
    for char in html:
        cp = ord(char)
        if 0x0900 <= cp <= 0x097F: scripts.add('devanagari')
        elif 0x0980 <= cp <= 0x09FF: scripts.add('bengali')
        elif 0x0A00 <= cp <= 0x0A7F: scripts.add('gurmukhi')
        elif 0x0A80 <= cp <= 0x0AFF: scripts.add('gujarati')
        elif 0x0B00 <= cp <= 0x0B7F: scripts.add('odia')
        elif 0x0B80 <= cp <= 0x0BFF: scripts.add('tamil')
        elif 0x0C00 <= cp <= 0x0C7F: scripts.add('telugu')
        elif 0x0C80 <= cp <= 0x0CFF: scripts.add('kannada')
        elif 0x0D00 <= cp <= 0x0D7F: scripts.add('malayalam')
        elif 0x0600 <= cp <= 0x06FF: scripts.add('arabic')
        if len(scripts) == 10:
            break
    return scripts


def _build_weasyprint_indic_font_css() -> str:
    """Return @font-face rules for installed Noto Indic fonts (WeasyPrint fallback)."""
    NOTO_DIR_CANDIDATES = [
        '/usr/share/fonts/truetype/noto',
        '/usr/share/fonts/noto',
        '/usr/local/share/fonts/noto',
        '/Library/Fonts',
    ]
    NOTO_INDIC_FONTS = [
        ('Noto Sans Devanagari', 'NotoSansDevanagari-Regular.ttf', 'NotoSansDevanagari-Bold.ttf',
         'U+0900-097F, U+200C-200D, U+20A8, U+20B9, U+25CC, U+A8E0-A8FB'),
        ('Noto Sans Bengali',    'NotoSansBengali-Regular.ttf',    'NotoSansBengali-Bold.ttf',
         'U+0980-09FF'),
        ('Noto Sans Gurmukhi',   'NotoSansGurmukhi-Regular.ttf',   'NotoSansGurmukhi-Bold.ttf',
         'U+0A00-0A7F'),
        ('Noto Sans Gujarati',   'NotoSansGujarati-Regular.ttf',   'NotoSansGujarati-Bold.ttf',
         'U+0A80-0AFF'),
        ('Noto Sans Oriya',      'NotoSansOriya-Regular.ttf',      'NotoSansOriya-Bold.ttf',
         'U+0B00-0B7F'),
        ('Noto Sans Tamil',      'NotoSansTamil-Regular.ttf',      'NotoSansTamil-Bold.ttf',
         'U+0B80-0BFF'),
        ('Noto Sans Telugu',     'NotoSansTelugu-Regular.ttf',     'NotoSansTelugu-Bold.ttf',
         'U+0C00-0C7F'),
        ('Noto Sans Kannada',    'NotoSansKannada-Regular.ttf',    'NotoSansKannada-Bold.ttf',
         'U+0C80-0CFF'),
        ('Noto Sans Malayalam',  'NotoSansMalayalam-Regular.ttf',  'NotoSansMalayalam-Bold.ttf',
         'U+0D00-0D7F'),
        ('Noto Nastaliq Urdu',   'NotoNastaliqUrdu-Regular.ttf',   'NotoNastaliqUrdu-Bold.ttf',
         'U+0600-06FF, U+0750-077F, U+FB50-FDFF, U+FE70-FEFF'),
    ]
    noto_dir = next((d for d in NOTO_DIR_CANDIDATES if os.path.isdir(d)), None)
    if not noto_dir:
        return ''
    rules = []
    for family, reg_file, bold_file, unicode_range in NOTO_INDIC_FONTS:
        reg_path = os.path.join(noto_dir, reg_file)
        bold_path = os.path.join(noto_dir, bold_file)
        if not os.path.exists(reg_path):
            continue
        rules.append(
            f"@font-face {{\n"
            f"  font-family: '{family}';\n"
            f"  font-weight: normal;\n"
            f"  src: url('{reg_path}') format('truetype');\n"
            f"  unicode-range: {unicode_range};\n"
            f"}}"
        )
        if os.path.exists(bold_path):
            rules.append(
                f"@font-face {{\n"
                f"  font-family: '{family}';\n"
                f"  font-weight: bold;\n"
                f"  src: url('{bold_path}') format('truetype');\n"
                f"  unicode-range: {unicode_range};\n"
                f"}}"
            )
    return '\n'.join(rules)


def _build_export_html(body_html: str, template_name: str = '') -> str:
    """Wrap body HTML with page dimensions, fonts, and layout CSS from the original DOCX template."""
    pi = _get_template_page_info(template_name)
    w, h = pi['width_mm'], pi['height_mm']
    mt, mb, ml, mr = pi['margin_top_mm'], pi['margin_bottom_mm'], pi['margin_left_mm'], pi['margin_right_mm']
    content_w_mm = pi['content_width_mm']
    content_w_px = round(content_w_mm * 96 / 25.4)

    # ── Scan HTML fast path ───────────────────────────────────────────────
    # body_html already contains Sarvam's <style> block with layout CSS.
    # Only inject @page dimensions — do NOT override with generic body/p styles.
    if body_html.lstrip().startswith('<style'):
        patched = body_html
        patched = re.sub(
            r'font-family\s*:\s*["\']?eShabda[^;"\'>]*["\']?\s*,?\s*serif',
            "font-family: 'Noto Serif', Georgia, serif", patched
        )
        patched = re.sub(
            r'font-family\s*:\s*["\']?eShabda[^;"\'>]*["\']?',
            "font-family: 'Noto Serif', Georgia, serif", patched
        )
        patched = re.sub(
            r'(\.page-body-container\s*\{[^}]*?)padding\s*:[^;]+;',
            r'\1padding: 0;', patched, flags=re.DOTALL
        )
        patched = re.sub(
            r'(\.page-body-container\s*\{[^}]*?)margin\s*:[^;]+;',
            r'\1margin: 0;', patched, flags=re.DOTALL
        )
        patched = re.sub(r'min-height\s*:\s*100vh\s*;?', '', patched)
        footer_html = pi.get('footer_html', '')
        return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Noto+Serif&family=Noto+Sans&display=swap" rel="stylesheet">
<style>
  @page {{ size: {w}mm {h}mm; margin: {mt}mm {mr}mm {mb}mm {ml}mm; }}
</style>
</head><body>{patched}{footer_html}</body></html>"""

    fonts = pi.get('fonts', set())
    body_font = pi.get('body_font', 'Calibri')

    indic_scripts = _detect_indic_scripts(body_html)

    all_gfont_families = set(fonts)
    for script in indic_scripts:
        family_name, _ = _INDIC_FONT_MAP[script]
        all_gfont_families.add(family_name)

    gfonts_link = ''
    if all_gfont_families:
        families_param = '&family='.join(
            f.replace(' ', '+') for f in sorted(all_gfont_families)
        )
        gfonts_link = (
            f'<link rel="preconnect" href="https://fonts.googleapis.com">\n'
            f'<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
            f'<link href="https://fonts.googleapis.com/css2?family={families_param}&display=swap" rel="stylesheet">'
        )

    indic_font_face_css = ''
    for script in indic_scripts:
        family_name, unicode_range = _INDIC_FONT_MAP[script]
        indic_font_face_css += (
            f"\n  @font-face {{\n"
            f"    font-family: '{family_name}';\n"
            f"    src: local('{family_name}');\n"
            f"    unicode-range: {unicode_range};\n"
            f"  }}"
        )

    indic_font_stack = ', '.join(
        f"'{_INDIC_FONT_MAP[s][0]}'" for s in sorted(indic_scripts)
    )
    body_font_css = f"'{body_font}', {indic_font_stack}, sans-serif" if indic_font_stack \
        else (f"'{body_font}', sans-serif" if body_font else "'Calibri', sans-serif")

    footer_html = pi.get('footer_html', '')

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
{gfonts_link}
<style>{indic_font_face_css}
  @page {{
    size: {w}mm {h}mm;
    margin: {mt}mm {mr}mm {mb}mm {ml}mm;
  }}
  html, body {{
    margin: 0; padding: 0;
    font-family: {body_font_css};
    font-size: 11pt; color: #000; line-height: 1.5;
    text-align: left;
  }}
  table {{ border-collapse: collapse; margin: 0; }}
  td, th {{ vertical-align: top; word-wrap: break-word; overflow-wrap: break-word; box-sizing: border-box; }}
  img {{ max-width: 100%; height: auto; }}
  p {{ margin: 0; padding: 0; }}
  strong {{ font-weight: 700; }}
  ol, ul {{ margin: 4pt 0; padding-left: 20pt; }}
  li {{ margin: 2pt 0; }}
  div[style*="page-break"] {{ page-break-after: always; }}
  tr {{ page-break-inside: avoid; }}
</style>
</head><body>{body_html}{footer_html}</body></html>"""


def _html_to_pdf_puppeteer(full_html: str) -> bytes:
    """Render HTML to PDF via Node.js/Puppeteer. Falls back to WeasyPrint."""
    script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'puppeteer_export.js')
    if not os.path.exists(script):
        raise RuntimeError('puppeteer_export.js not found')

    with tempfile.NamedTemporaryFile(delete=False, suffix='.html', mode='w', encoding='utf-8') as f:
        f.write(full_html)
        html_path = f.name
    pdf_path = html_path.replace('.html', '.pdf')
    try:
        result = subprocess.run(
            ['node', script, html_path, pdf_path],
            capture_output=True, text=True, timeout=60
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr or 'Puppeteer failed')
        with open(pdf_path, 'rb') as f:
            return f.read()
    finally:
        for p in (html_path, pdf_path):
            try:
                os.unlink(p)
            except OSError:
                pass


def _weasyprint_pdf(full_html: str) -> bytes:
    """Render HTML to PDF via WeasyPrint with local Indic font injection."""
    indic_css = _build_weasyprint_indic_font_css()
    if indic_css:
        full_html = full_html.replace('</head>', f'<style>\n{indic_css}\n</style>\n</head>', 1)
    from weasyprint import HTML
    return HTML(string=full_html).write_pdf()


def html_to_pdf(html: str, output_path: str, template_name: str = '') -> str:
    """Convert HTML to PDF. Tries WeasyPrint first, falls back to Puppeteer."""
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    full_html = _build_export_html(html, template_name)

    try:
        pdf_bytes = _weasyprint_pdf(full_html)
    except Exception:
        pdf_bytes = _html_to_pdf_puppeteer(full_html)

    with open(output_path, 'wb') as f:
        f.write(pdf_bytes)
    return output_path


def html_to_docx(html: str, output_path: str, template_name: str = '',
                  translation_map: dict | None = None) -> str:
    """Export translated HTML to DOCX.

    Strategy (in order):
    1. LibreOffice headless HTML→DOCX with template style transplant (best fidelity)
    2. Template-based in-place text replacement (if translation_map keys match template)
    3. python-docx fallback (basic HTML→DOCX)
    """
    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    # Strategy 1: LibreOffice-based conversion (best quality)
    lo_result = _libreoffice_html_to_docx(html, output_path, template_name)
    if lo_result:
        return output_path

    # Strategy 2: Template-based fill (if translation_map keys match template text)
    if template_name and translation_map:
        template_path = os.path.join(TEMPLATES_DIR, template_name)
        if os.path.exists(template_path):
            replaced = _fill_docx_from_template(template_path, translation_map, output_path)
            if replaced:
                return output_path

    # Strategy 3: python-docx fallback
    _html_to_docx_fallback(html, output_path, template_name)
    return output_path


def _libreoffice_html_to_docx(html: str, output_path: str, template_name: str = '') -> bool:
    """Convert HTML to DOCX via LibreOffice headless, then transplant styles from
    the original DOCX template. Returns True on success, False if LibreOffice unavailable."""
    lo_bin = 'libreoffice'
    try:
        result = subprocess.run(
            ['which', lo_bin], capture_output=True, text=True, timeout=5
        )
        if result.returncode != 0:
            return False
    except Exception:
        return False

    pi = _get_template_page_info(template_name)
    content_w_px = round(pi['content_width_mm'] * 96 / 25.4)
    content_w_twips = round(pi['content_width_mm'] / 25.4 * 1440)

    soup = BeautifulSoup(html, 'html.parser')
    tables_html = soup.find_all('table')
    table_width_pcts = []
    for tbl in tables_html:
        style = tbl.get('style', '')
        m = re.search(r'width\s*:\s*([\d.]+)px', style)
        tbl_pct = min(100, round(float(m.group(1)) / content_w_px * 100)) if m else 100
        first_row = tbl.find('tr')
        col_pcts = []
        if first_row:
            cells = first_row.find_all(['td', 'th'])
            for cell in cells:
                cs = cell.get('style', '')
                cm = re.search(r'width\s*:\s*([\d.]+)px', cs)
                if cm:
                    col_pcts.append(min(100, round(float(cm.group(1)) / content_w_px * 100)))
        table_width_pcts.append((tbl_pct, col_pcts))

    full_html = _build_export_html(str(soup), template_name)

    html_tmp = tempfile.NamedTemporaryFile(delete=False, suffix='.html', mode='w', encoding='utf-8')
    html_tmp.write(full_html)
    html_tmp.close()

    out_dir = tempfile.mkdtemp()
    try:
        result = subprocess.run(
            ['libreoffice', '--headless', '--convert-to', 'docx:MS Word 2007 XML',
             '--outdir', out_dir, html_tmp.name],
            capture_output=True, text=True, timeout=120
        )
        if result.returncode != 0:
            return False

        docx_files = _glob.glob(os.path.join(out_dir, '*.docx'))
        if not docx_files:
            return False

        fix_buf = io.BytesIO()
        with open(docx_files[0], 'rb') as f:
            fix_buf.write(f.read())
        fix_buf.seek(0)

        template_path_full = os.path.join(TEMPLATES_DIR, template_name) if template_name else None
        if template_path_full and os.path.exists(template_path_full):
            try:
                import zipfile as _zf
                with _zf.ZipFile(template_path_full, 'r') as tz:
                    tmpl_styles = tz.read('word/styles.xml')
                    tmpl_files = tz.namelist()
                    tmpl_theme = tz.read('word/theme/theme1.xml') if 'word/theme/theme1.xml' in tmpl_files else None

                fix_buf.seek(0)
                patched = io.BytesIO()
                with _zf.ZipFile(fix_buf, 'r') as zin, _zf.ZipFile(patched, 'w', _zf.ZIP_DEFLATED) as zout:
                    for item in zin.infolist():
                        if item.filename == 'word/styles.xml':
                            zout.writestr(item, tmpl_styles)
                        elif item.filename == 'word/theme/theme1.xml' and tmpl_theme:
                            zout.writestr(item, tmpl_theme)
                        else:
                            zout.writestr(item, zin.read(item.filename))

                try:
                    from lxml import etree as _et2
                    W2 = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
                    def _w2(t): return '{' + W2 + '}' + t

                    tmpl_doc_tmp = Document(template_path_full)
                    tmpl_style_by_pos = []
                    for tp in tmpl_doc_tmp.paragraphs:
                        pPr2 = tp._p.find(_w2('pPr'))
                        pSt2 = pPr2.find(_w2('pStyle')) if pPr2 is not None else None
                        sid = pSt2.get(_w2('val')) if pSt2 is not None else 'Normal'
                        tmpl_style_by_pos.append(sid or 'Normal')

                    patched.seek(0)
                    patched2 = io.BytesIO()
                    with _zf.ZipFile(patched, 'r') as zin2, _zf.ZipFile(patched2, 'w', _zf.ZIP_DEFLATED) as zout2:
                        for item in zin2.infolist():
                            data = zin2.read(item.filename)
                            if item.filename == 'word/document.xml':
                                root2 = _et2.fromstring(data)
                                body2 = root2.find('.//' + _w2('body'))
                                body_paras = [p for p in body2 if _et2.QName(p.tag).localname == 'p'] if body2 is not None else []
                                for p_idx, p_el in enumerate(body_paras):
                                    target_sid = tmpl_style_by_pos[p_idx] if p_idx < len(tmpl_style_by_pos) else 'Normal'
                                    pPr_el = p_el.find(_w2('pPr'))
                                    if pPr_el is None:
                                        pPr_el = _et2.SubElement(p_el, _w2('pPr'))
                                        p_el.insert(0, pPr_el)
                                    pSt_el = pPr_el.find(_w2('pStyle'))
                                    if pSt_el is None:
                                        pSt_el = _et2.SubElement(pPr_el, _w2('pStyle'))
                                        pPr_el.insert(0, pSt_el)
                                    pSt_el.set(_w2('val'), target_sid)
                                data = _et2.tostring(root2, xml_declaration=True, encoding='UTF-8', standalone=True)
                            zout2.writestr(item, data)
                    patched2.seek(0)
                    fix_buf = patched2
                except Exception:
                    patched.seek(0)
                    fix_buf = patched
            except Exception:
                fix_buf.seek(0)

        fix_buf.seek(0)
        doc = Document(fix_buf)

        for para in doc.paragraphs:
            sname = para.style.name if para.style else ''
            pPr_el = para._p.find(qn('w:pPr'))
            if pPr_el is not None:
                pPr_rPr = pPr_el.find(qn('w:rPr'))
                if pPr_rPr is not None:
                    for tag in (qn('w:rFonts'), qn('w:sz'), qn('w:szCs')):
                        el = pPr_rPr.find(tag)
                        if el is not None:
                            pPr_rPr.remove(el)
            is_styled = any(sname.startswith(p) for p in ('Heading', 'Title', 'Subtitle', 'Caption'))
            for run in para.runs:
                rPr = run._r.find(qn('w:rPr'))
                if rPr is None:
                    continue
                for tag in (qn('w:sz'), qn('w:szCs')):
                    el = rPr.find(tag)
                    if el is not None:
                        rPr.remove(el)
                rFonts = rPr.find(qn('w:rFonts'))
                if rFonts is not None:
                    W_NS = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
                    for attr in ('{%s}ascii' % W_NS, '{%s}hAnsi' % W_NS, '{%s}cs' % W_NS):
                        v = rFonts.get(attr)
                        if v and ';' in v:
                            rFonts.set(attr, v.split(';')[0].strip("' "))
                    rPr.remove(rFonts)
                if is_styled:
                    for tag in (qn('w:b'), qn('w:bCs')):
                        el = rPr.find(tag)
                        if el is not None:
                            rPr.remove(el)

        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    for para in cell.paragraphs:
                        para.paragraph_format.space_after = Pt(0)
                        para.paragraph_format.space_before = Pt(0)

        if template_path_full and os.path.exists(template_path_full):
            try:
                tmpl_doc = Document(template_path_full)
                for ti, (tbl, tmpl_tbl) in enumerate(zip(doc.tables, tmpl_doc.tables)):
                    for ri, (row, tmpl_row) in enumerate(zip(tbl.rows, tmpl_tbl.rows)):
                        tmpl_trPr = tmpl_row._tr.find(qn('w:trPr'))
                        if tmpl_trPr is None:
                            continue
                        tmpl_trH = tmpl_trPr.find(qn('w:trHeight'))
                        if tmpl_trH is None:
                            continue
                        h_val = tmpl_trH.get(qn('w:val'))
                        h_rule = tmpl_trH.get(qn('w:hRule'), 'auto')
                        if not h_val:
                            continue
                        trPr = row._tr.find(qn('w:trPr'))
                        if trPr is None:
                            trPr = OxmlElement('w:trPr')
                            row._tr.insert(0, trPr)
                        trH = trPr.find(qn('w:trHeight'))
                        if trH is None:
                            trH = OxmlElement('w:trHeight')
                            trPr.append(trH)
                        trH.set(qn('w:val'), h_val)
                        trH.set(qn('w:hRule'), h_rule)
            except Exception:
                pass

        for ti, table in enumerate(doc.tables):
            if ti >= len(table_width_pcts):
                break
            tbl_pct, col_pcts = table_width_pcts[ti]
            tbl_w_twips = round(content_w_twips * tbl_pct / 100)

            tblPr = table._tbl.find(qn('w:tblPr'))
            if tblPr is None:
                tblPr = OxmlElement('w:tblPr')
                table._tbl.insert(0, tblPr)
            tblW = tblPr.find(qn('w:tblW'))
            if tblW is None:
                tblW = OxmlElement('w:tblW')
                tblPr.append(tblW)
            tblW.set(qn('w:w'), str(tbl_w_twips))
            tblW.set(qn('w:type'), 'dxa')

            if col_pcts:
                tblGrid = table._tbl.find(qn('w:tblGrid'))
                if tblGrid is not None:
                    gridCols = tblGrid.findall(qn('w:gridCol'))
                    for ci, gc in enumerate(gridCols):
                        if ci < len(col_pcts):
                            gc.set(qn('w:w'), str(round(content_w_twips * col_pcts[ci] / 100)))
                for row in table.rows:
                    cells = row.cells
                    seen = set()
                    unique = [c for c in cells if id(c._tc) not in seen and not seen.add(id(c._tc))]
                    for ci, cell in enumerate(unique):
                        if ci < len(col_pcts):
                            tcPr = cell._tc.find(qn('w:tcPr'))
                            if tcPr is None:
                                tcPr = OxmlElement('w:tcPr')
                                cell._tc.insert(0, tcPr)
                            tcW = tcPr.find(qn('w:tcW'))
                            if tcW is None:
                                tcW = OxmlElement('w:tcW')
                                tcPr.append(tcW)
                            tcW.set(qn('w:w'), str(round(content_w_twips * col_pcts[ci] / 100)))
                            tcW.set(qn('w:type'), 'dxa')

        out_buf = io.BytesIO()
        doc.save(out_buf)
        out_buf.seek(0)
        with open(output_path, 'wb') as f:
            f.write(out_buf.read())
        return True
    finally:
        try:
            os.unlink(html_tmp.name)
        except Exception:
            pass
        try:
            import shutil
            shutil.rmtree(out_dir, ignore_errors=True)
        except Exception:
            pass


def _fill_docx_from_template(template_path: str, translation_map: dict, output_path: str) -> bool:
    """Open original DOCX template, replace placeholder text with translations, save.

    Returns True if any replacements were made, False otherwise.
    """
    doc = Document(template_path)

    sorted_map = sorted(translation_map.items(), key=lambda x: len(x[0]), reverse=True)

    def _replace_in_paragraph(paragraph):
        nonlocal total_replaced
        full_text = ''.join(run.text or '' for run in paragraph.runs)
        for key, value in sorted_map:
            if not key or not value:
                continue
            if key not in full_text:
                continue
            new_full = full_text.replace(key, value)
            if new_full == full_text:
                continue
            total_replaced += 1
            remaining = new_full
            for run in paragraph.runs:
                run_text = run.text or ''
                if not run_text:
                    continue
                if not remaining:
                    run.text = ''
                elif run_text in remaining:
                    idx = remaining.index(run_text)
                    run.text = remaining[idx:idx + len(run_text)]
                    remaining = remaining[idx + len(run_text):]
                else:
                    chunk = remaining[:len(run_text)]
                    run.text = chunk
                    remaining = remaining[len(chunk):]
            break

    total_replaced = 0

    for para in doc.paragraphs:
        _replace_in_paragraph(para)

    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                for para in cell.paragraphs:
                    _replace_in_paragraph(para)

    if total_replaced > 0:
        doc.save(output_path)
    return total_replaced > 0


def _html_to_docx_fallback(html: str, output_path: str, template_name: str = '') -> None:
    """Fallback: convert HTML to DOCX using python-docx."""
    soup = BeautifulSoup(html, 'html.parser')
    doc = Document()
    _apply_template_margins(doc, template_name)

    for element in soup.children:
        if not hasattr(element, 'name'):
            continue
        if element.name == 'table':
            _add_table_to_doc(doc, element)
        elif element.name in ('p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
            _add_paragraph_to_doc(doc, element)
        elif element.name == 'div':
            for child in element.children:
                if not hasattr(child, 'name'):
                    continue
                if child.name == 'table':
                    _add_table_to_doc(doc, child)
                elif child.name in ('p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
                    _add_paragraph_to_doc(doc, child)

    if len(doc.paragraphs) == 0 and len(doc.tables) == 0:
        for p_tag in soup.find_all(['p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6']):
            _add_paragraph_to_doc(doc, p_tag)
        for t_tag in soup.find_all('table'):
            _add_table_to_doc(doc, t_tag)

    doc.save(output_path)


def _apply_template_margins(doc: Document, template_name: str):
    """Copy page margins from original DOCX template."""
    if not template_name:
        return
    template_path = os.path.join(TEMPLATES_DIR, template_name)
    if not os.path.exists(template_path):
        return
    try:
        tmpl = Document(template_path)
        sec = tmpl.sections[0]
        sec_out = doc.sections[0]
        if sec.page_width: sec_out.page_width = sec.page_width
        if sec.page_height: sec_out.page_height = sec.page_height
        if sec.top_margin: sec_out.top_margin = sec.top_margin
        if sec.bottom_margin: sec_out.bottom_margin = sec.bottom_margin
        if sec.left_margin: sec_out.left_margin = sec.left_margin
        if sec.right_margin: sec_out.right_margin = sec.right_margin
    except Exception:
        pass


def _parse_style(style_str: str) -> dict:
    """Parse inline CSS style string into dict."""
    styles = {}
    if not style_str:
        return styles
    for part in style_str.split(';'):
        part = part.strip()
        if ':' in part:
            key, val = part.split(':', 1)
            styles[key.strip().lower()] = val.strip()
    return styles


def _css_to_pt(val: str) -> Pt | None:
    """Convert CSS size value to docx Pt."""
    if not val:
        return None
    val = val.strip().lower()
    m = re.match(r'^([\d.]+)\s*(pt|px|em|rem)', val)
    if m:
        num = float(m.group(1))
        unit = m.group(2)
        if unit == 'pt': return Pt(num)
        elif unit == 'px': return Pt(num * 0.75)
        elif unit in ('em', 'rem'): return Pt(num * 12)
    try:
        return Pt(float(val))
    except ValueError:
        return None


def _css_color_to_hex(val: str) -> str | None:
    """Convert CSS color to hex string for docx."""
    if not val:
        return None
    val = val.strip().lower()
    m = re.match(r'^#([0-9a-f]{3,8})$', val)
    if m:
        hex_val = m.group(1)
        if len(hex_val) == 3:
            hex_val = ''.join(c * 2 for c in hex_val)
        return hex_val[:6]
    m = re.match(r'^rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)$', val)
    if m:
        return f'{int(m.group(1)):02x}{int(m.group(2)):02x}{int(m.group(3)):02x}'
    return None


def _apply_run_style(run, styles: dict):
    """Apply CSS inline styles to a python-docx run."""
    if 'font-size' in styles:
        pt = _css_to_pt(styles['font-size'])
        if pt: run.font.size = pt
    if 'font-weight' in styles:
        if styles['font-weight'] in ('bold', '700', '800', '900'):
            run.bold = True
    if 'font-style' in styles:
        if styles['font-style'] == 'italic':
            run.italic = True
    if 'text-decoration' in styles:
        if 'underline' in styles['text-decoration']: run.underline = True
        if 'line-through' in styles['text-decoration']: run.font.strike = True
    if 'color' in styles:
        hex_color = _css_color_to_hex(styles['color'])
        if hex_color:
            from docx.shared import RGBColor
            run.font.color.rgb = RGBColor(int(hex_color[:2], 16), int(hex_color[2:4], 16), int(hex_color[4:6], 16))
    if 'background-color' in styles:
        hex_color = _css_color_to_hex(styles['background-color'])
        if hex_color:
            rPr = run._element.get_or_add_rPr()
            shd = OxmlElement('w:shd')
            shd.set(qn('w:val'), 'clear')
            shd.set(qn('w:color'), 'auto')
            shd.set(qn('w:fill'), hex_color)
            rPr.append(shd)
    font_name = styles.get('font-family', '').strip().strip("'\"").split(',')[0].strip()
    if font_name and font_name.lower() not in ('arial', 'sans-serif', 'serif', 'monospace'):
        run.font.name = font_name
        r = run._element
        rPr = r.get_or_add_rPr()
        rFonts = rPr.find(qn('w:rFonts'))
        if rFonts is None:
            rFonts = OxmlElement('w:rFonts')
            rPr.insert(0, rFonts)
        rFonts.set(qn('w:ascii'), font_name)
        rFonts.set(qn('w:hAnsi'), font_name)


def _apply_paragraph_style(para, styles: dict):
    """Apply paragraph-level CSS styles."""
    if 'text-align' in styles:
        align = styles['text-align']
        if align == 'center': para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif align in ('right', 'end'): para.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        elif align in ('justify', 'left', 'start'):
            para.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY if align == 'justify' else WD_ALIGN_PARAGRAPH.LEFT
    pf = para.paragraph_format
    if 'margin-top' in styles:
        pt = _css_to_pt(styles['margin-top'])
        if pt: pf.space_before = pt
    if 'margin-bottom' in styles:
        pt = _css_to_pt(styles['margin-bottom'])
        if pt: pf.space_after = pt
    if 'line-height' in styles:
        val = styles['line-height'].strip()
        m = re.match(r'^([\d.]+)(%)?$', val)
        if m:
            num = float(m.group(1))
            if m.group(2): pf.line_spacing = num / 100
            elif 0 < num < 10: pf.line_spacing = num


def _add_paragraph_to_doc(doc: Document, p_tag) -> None:
    """Add an HTML <p> or heading element to the document."""
    tag_name = p_tag.name
    styles = _parse_style(p_tag.get('style', ''))
    if tag_name in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
        para = doc.add_heading(level=min(int(tag_name[1]), 4))
    else:
        para = doc.add_paragraph()
    _apply_paragraph_style(para, styles)
    for child in p_tag.children:
        if hasattr(child, 'name') and child.name:
            if child.name in ('strong', 'b'):
                run = para.add_run(child.get_text())
                run.bold = True
                if 'style' in child.attrs: _apply_run_style(run, _parse_style(child['style']))
            elif child.name in ('em', 'i'):
                run = para.add_run(child.get_text())
                run.italic = True
                if 'style' in child.attrs: _apply_run_style(run, _parse_style(child['style']))
            elif child.name == 'span':
                run = para.add_run(child.get_text())
                if 'style' in child.attrs: _apply_run_style(run, _parse_style(child['style']))
            elif child.name in ('u',):
                run = para.add_run(child.get_text())
                run.underline = True
                if 'style' in child.attrs: _apply_run_style(run, _parse_style(child['style']))
            elif child.name in ('s', 'strike', 'del'):
                run = para.add_run(child.get_text())
                run.font.strike = True
                if 'style' in child.attrs: _apply_run_style(run, _parse_style(child['style']))
            else:
                text = child.get_text()
                if text:
                    run = para.add_run(text)
                    if 'style' in child.attrs: _apply_run_style(run, _parse_style(child['style']))
        else:
            text = str(child)
            if text.strip():
                run = para.add_run(text)


def _add_table_to_doc(doc: Document, table_tag) -> None:
    """Add an HTML table to the document, preserving inline styles."""
    rows = table_tag.find_all('tr')
    if not rows: return
    num_cols = max(len(r.find_all(['td', 'th'])) for r in rows)
    if num_cols == 0: return
    tbl = doc.add_table(rows=0, cols=num_cols)
    tbl.style = 'Table Grid'

    tbl_styles = _parse_style(table_tag.get('style', ''))
    if 'width' in tbl_styles:
        w = tbl_styles['width']
        m = re.match(r'^([\d.]+)(px|%|mm|cm|in)', w)
        if m:
            val = float(m.group(1))
            unit = m.group(2)
            if unit == 'px': tbl.width = Emu(int(val * 9525))
            elif unit == '%': tbl.width = Emu(int(val * 9525 * 6))

    for row_tag in rows:
        cells = row_tag.find_all(['td', 'th'])
        if not cells: continue
        row = tbl.add_row()

        row_styles = _parse_style(row_tag.get('style', ''))
        if 'height' in row_styles:
            pt = _css_to_pt(row_styles['height'])
            if pt:
                tr = row._tr
                trPr = tr.get_or_add_trPr()
                trHeight = OxmlElement('w:trHeight')
                trHeight.set(qn('w:val'), str(int(pt / 12700 * 1440)))
                trHeight.set(qn('w:hRule'), 'atLeast')
                trPr.append(trHeight)

        for ci, cell_tag in enumerate(cells):
            if ci >= num_cols: break
            cell = row.cells[ci]
            cell_styles = _parse_style(cell_tag.get('style', ''))

            if 'background-color' in cell_styles:
                hex_color = _css_color_to_hex(cell_styles['background-color'])
                if hex_color:
                    tc = cell._tc
                    tcPr = tc.get_or_add_tcPr()
                    shd = OxmlElement('w:shd')
                    shd.set(qn('w:val'), 'clear')
                    shd.set(qn('w:color'), 'auto')
                    shd.set(qn('w:fill'), hex_color)
                    tcPr.append(shd)

            for p_tag in cell_tag.find_all(['p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6']):
                if cell.paragraphs:
                    para = cell.paragraphs[0] if cell.paragraphs[0].text == '' and len(cell.paragraphs) == 1 else cell.add_paragraph()
                else:
                    para = cell.add_paragraph()
                p_styles = _parse_style(p_tag.get('style', ''))
                _apply_paragraph_style(para, p_styles)
                for child in p_tag.children:
                    if hasattr(child, 'name') and child.name:
                        if child.name in ('strong', 'b'):
                            run = para.add_run(child.get_text())
                            run.bold = True
                            if 'style' in child.attrs: _apply_run_style(run, _parse_style(child['style']))
                        elif child.name in ('em', 'i'):
                            run = para.add_run(child.get_text())
                            run.italic = True
                            if 'style' in child.attrs: _apply_run_style(run, _parse_style(child['style']))
                        elif child.name == 'span':
                            run = para.add_run(child.get_text())
                            if 'style' in child.attrs: _apply_run_style(run, _parse_style(child['style']))
                        elif child.name in ('u',):
                            run = para.add_run(child.get_text())
                            run.underline = True
                            if 'style' in child.attrs: _apply_run_style(run, _parse_style(child['style']))
                        elif child.name in ('s', 'strike', 'del'):
                            run = para.add_run(child.get_text())
                            run.font.strike = True
                            if 'style' in child.attrs: _apply_run_style(run, _parse_style(child['style']))
                        else:
                            text = child.get_text()
                            if text:
                                run = para.add_run(text)
                                if 'style' in child.attrs: _apply_run_style(run, _parse_style(child['style']))
                    else:
                        text = str(child)
                        if text.strip():
                            run = para.add_run(text)
