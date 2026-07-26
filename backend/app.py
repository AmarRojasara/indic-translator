"""Main Flask application entry point."""
import os
from flask import Flask, send_from_directory
from flask_cors import CORS
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env'))

from .config import (
    FLASK_SECRET_KEY, FLASK_DEBUG, TEMPLATES_DIR,
    PARSED_DOCS_DIR, STORAGE_DIR, OUTPUT_DIR,
)


def create_app():
    app = Flask(__name__, static_folder=None)
    app.secret_key = FLASK_SECRET_KEY
    app.config['MAX_CONTENT_LENGTH'] = 50 * 1024 * 1024
    CORS(app)

    os.makedirs(TEMPLATES_DIR, exist_ok=True)
    os.makedirs(PARSED_DOCS_DIR, exist_ok=True)
    os.makedirs(STORAGE_DIR, exist_ok=True)
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    from .routes.templates import bp as templates_bp
    from .routes.fill_digitally import bp as fill_bp
    from .routes.scan_translate import bp as scan_bp
    from .routes.print_template import bp as print_bp
    app.register_blueprint(templates_bp)
    app.register_blueprint(fill_bp)
    app.register_blueprint(scan_bp)
    app.register_blueprint(print_bp)

    frontend_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'frontend', 'dist')

    @app.route('/')
    def serve_index():
        if os.path.exists(frontend_dir):
            return send_from_directory(frontend_dir, 'index.html')
        return jsonify({"message": "Backend running. Frontend not built yet."}), 200

    @app.route('/<path:path>')
    def serve_static(path):
        if os.path.exists(os.path.join(frontend_dir, path)):
            return send_from_directory(frontend_dir, path)
        if os.path.exists(frontend_dir):
            return send_from_directory(frontend_dir, 'index.html')
        return jsonify({"error": "Not found"}), 404

    @app.route('/output/<path:filename>')
    def serve_output(filename):
        return send_from_directory(OUTPUT_DIR, filename)

    @app.errorhandler(Exception)
    def handle_error(e):
        return jsonify({"error": str(e)}), 500

    return app


if __name__ == '__main__':
    app = create_app()
    app.run(debug=FLASK_DEBUG, port=5050, host='0.0.0.0')
