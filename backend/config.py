import os
from dotenv import load_dotenv

load_dotenv()

SARVAM_API_KEY = os.getenv("SARVAM_API_KEY", "")
FLASK_SECRET_KEY = os.getenv("FLASK_SECRET_KEY", "dev-secret-key")
FLASK_DEBUG = os.getenv("FLASK_DEBUG", "false").lower() == "true"
MAX_UPLOAD_SIZE_MB = int(os.getenv("MAX_UPLOAD_SIZE_MB", "50"))

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")
PARSED_DOCS_DIR = os.path.join(BASE_DIR, "parsed_docs")
STORAGE_DIR = os.path.join(BASE_DIR, "storage")
OUTPUT_DIR = os.path.join(BASE_DIR, "output")

SUPPORTED_LANGUAGES = {
    "hi-IN": "Hindi",
    "bn-IN": "Bengali",
    "ta-IN": "Tamil",
    "te-IN": "Telugu",
    "mr-IN": "Marathi",
    "gu-IN": "Gujarati",
    "kn-IN": "Kannada",
    "ml-IN": "Malayalam",
    "pa-IN": "Punjabi",
    "od-IN": "Odia",
    "as-IN": "Assamese",
    "ur-IN": "Urdu",
    "sa-IN": "Sanskrit",
    "ne-IN": "Nepali",
    "doi-IN": "Dogri",
    "brx-IN": "Bodo",
    "kok-IN": "Konkani",
    "mai-IN": "Maithili",
    "sd-IN": "Sindhi",
    "ks-IN": "Kashmiri",
    "mni-IN": "Manipuri",
    "sat-IN": "Santali",
}

INDIC_SCRIPTS = [
    (range(0x0900, 0x097F), "Devanagari"),
    (range(0x0980, 0x09FF), "Bengali"),
    (range(0x0A00, 0x0A7F), "Gurmukhi"),
    (range(0x0A80, 0x0AFF), "Gujarati"),
    (range(0x0B00, 0x0B7F), "Odia"),
    (range(0x0B80, 0x0BFF), "Tamil"),
    (range(0x0C00, 0x0C7F), "Telugu"),
    (range(0x0C80, 0x0CFF), "Kannada"),
    (range(0x0D00, 0x0D7F), "Malayalam"),
    (range(0x0600, 0x06FF), "Arabic"),
]


def has_indic_script(text: str) -> bool:
    for char in text:
        cp = ord(char)
        for r, _ in INDIC_SCRIPTS:
            if cp in r:
                return True
    return False
