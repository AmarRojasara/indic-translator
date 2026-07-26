"""Template CRUD routes."""
from flask import Blueprint, request, jsonify, send_file
from werkzeug.utils import secure_filename
import os
from ..services.template_parser import (
    list_templates, save_template, delete_template,
    get_template_html, parse_docx_structure, get_template_path,
)
from ..config import TEMPLATES_DIR

bp = Blueprint('templates', __name__)

ALLOWED_EXTENSIONS = {'docx', 'pdf'}


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


@bp.route('/api/templates', methods=['GET'])
def get_templates():
    return jsonify(list_templates())


@bp.route('/api/templates/upload', methods=['POST'])
def upload_template():
    if 'file' not in request.files:
        return jsonify({"error": "No file provided"}), 400
    file = request.files['file']
    if file.filename == '':
        return jsonify({"error": "No file selected"}), 400
    if not allowed_file(file.filename):
        return jsonify({"error": "Only .docx and .pdf files are allowed"}), 400

    filename = secure_filename(file.filename)
    result = save_template(file.read(), filename)
    return jsonify(result), 201


@bp.route('/api/templates/<path:name>', methods=['DELETE'])
def delete_template_route(name):
    if delete_template(name):
        return jsonify({"ok": True})
    return jsonify({"error": "Template not found"}), 404


@bp.route('/api/templates/raw/<path:name>', methods=['GET'])
def get_raw_template(name):
    path = get_template_path(name)
    if not os.path.exists(path):
        return jsonify({"error": "Template not found"}), 404
    return send_file(path)


@bp.route('/api/templates/<path:name>/html', methods=['GET'])
def get_template_html_route(name):
    try:
        html = get_template_html(name)
        return jsonify({"html": html})
    except FileNotFoundError:
        return jsonify({"error": "Template not found"}), 404



