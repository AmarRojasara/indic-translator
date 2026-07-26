"""Print Template routes."""
from flask import Blueprint, request, jsonify, send_file
from ..services.template_parser import get_template_html
from ..services.fill_service import remove_texts_from_html
from ..services.export_service import html_to_pdf
import tempfile

bp = Blueprint('print_template', __name__)


@bp.route('/api/templates/<path:name>/print', methods=['POST'])
def print_template_route(name):
    data = request.get_json()
    texts_to_remove = data.get("texts_to_remove", [])
    try:
        html = get_template_html(name)
        cleaned = remove_texts_from_html(html, texts_to_remove)
        with tempfile.NamedTemporaryFile(suffix='.pdf', delete=False) as f:
            output_path = f.name
        html_to_pdf(cleaned, output_path, template_name=name)
        return send_file(output_path, mimetype='application/pdf', as_attachment=True,
                         download_name=f"{name.replace('.docx', '')}_blank.pdf")
    except Exception as e:
        return jsonify({"error": str(e)}), 500
