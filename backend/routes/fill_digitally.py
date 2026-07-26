"""Fill Digitally routes — parse templates, translate, export."""
from flask import Blueprint, request, jsonify, send_file
from ..services.template_parser import parse_docx_structure, get_template_path
from ..services.translator import translate_batch
from ..services.fill_service import fill_template, fill_template_from_blocks
from ..services.export_service import html_to_pdf, html_to_docx
from ..config import has_indic_script
import tempfile
import os

bp = Blueprint('fill_digitally', __name__)


@bp.route('/api/parse-template', methods=['POST'])
def parse_template():
    data = request.get_json()
    template_name = data.get("template_name")
    if not template_name:
        return jsonify({"error": "template_name is required"}), 400

    template_path = get_template_path(template_name)
    if not os.path.exists(template_path):
        return jsonify({"error": "Template not found"}), 404

    try:
        parsed = parse_docx_structure(template_path, template_name)
        return jsonify(parsed)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@bp.route('/api/translate-map', methods=['POST'])
def translate_map():
    try:
        data = request.get_json()
        texts = data.get("texts", {})
        source_lang = data.get("source_lang", "auto")

        if not texts:
            return jsonify({"error": "No texts provided"}), 400

        translations = translate_batch(texts, source_lang=source_lang)
        return jsonify({"translations": translations})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@bp.route('/api/export-preview', methods=['POST'])
def export_preview():
    data = request.get_json()
    html = data.get("html", "")
    fmt = data.get("format", "pdf")
    title = data.get("title", "document")
    template_name = data.get("template_name", "")
    translation_map = data.get("translation_map", {})

    if not html:
        return jsonify({"error": "No HTML content"}), 400

    try:
        with tempfile.NamedTemporaryFile(suffix=f'.{fmt}', delete=False) as f:
            output_path = f.name

        try:
            if fmt == "pdf":
                html_to_pdf(html, output_path, template_name)
                mimetype = 'application/pdf'
            elif fmt == "docx":
                html_to_docx(html, output_path, template_name, translation_map=translation_map)
                mimetype = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
            else:
                return jsonify({"error": f"Unsupported format: {fmt}"}), 400

            return send_file(output_path, mimetype=mimetype, as_attachment=True,
                             download_name=f"{title}_english.{fmt}")
        except Exception:
            try: os.unlink(output_path)
            except: pass
            raise
    except Exception as e:
        return jsonify({"error": str(e)}), 500
