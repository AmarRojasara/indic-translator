# Indic Translator Combined

A combined React + Python/Flask application for translating Indian language documents to English.

## Modules

### 1. Fill Digitally
- Select a DOCX/PDF template or start with a blank document
- Type content in any Indian language using CKEditor 5
- Generate English preview with one click
- Export as DOCX or PDF

### 2. Scan & Translate
- Select source language (22 Indian languages supported)
- Upload a scanned PDF or photo of a filled form
- Sarvam Document Intelligence extracts text + layout
- AI maps extracted values to template fields
- Sarvam Translate converts to English
- Download translated PDF

### 3. Print Template
- Select a template
- Tap text to mark for removal
- Download a clean PDF for printing
- Use the printed form with Scan & Translate

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Frontend | React 18 + TypeScript + Vite |
| Editor | CKEditor 5 (npm package) |
| UI | Mobile-first phone-mockup design |
| Backend | Python 3.12 + Flask |
| Translation | Sarvam AI Translate API |
| OCR/Vision | Sarvam Document Intelligence |
| DOCX Parsing | Mammoth + BeautifulSoup |
| PDF Export | Puppeteer (Node.js) |

## Project Structure

```
IndicTranslatorCombined/
├── frontend/                  # React app
│   ├── src/
│   │   ├── api/client.ts     # API client functions
│   │   ├── components/       # React components
│   │   │   ├── HomeScreen.tsx
│   │   │   ├── FillDigitallyScreen.tsx
│   │   │   ├── ScanTranslateScreen.tsx
│   │   │   ├── PrintTemplateScreen.tsx
│   │   │   ├── EditorScreen.tsx
│   │   │   ├── PhoneShell.tsx
│   │   │   └── common/
│   │   ├── styles/index.css  # Phone-mockup CSS
│   │   ├── App.tsx
│   │   └── main.tsx
│   ├── package.json
│   └── vite.config.ts
│
├── backend/                   # Python Flask app
│   ├── app.py                # Flask entry point
│   ├── config.py             # Configuration
│   ├── puppeteer_export.js   # PDF rendering script
│   ├── routes/
│   │   ├── templates.py      # Template CRUD
│   │   ├── fill_digitally.py # Parse + translate + export
│   │   ├── scan_translate.py # OCR + map + translate
│   │   └── print_template.py # Remove text + PDF
│   ├── services/
│   │   ├── mapping.py        # Field mapping engine
│   │   ├── translator.py     # Sarvam Translate client
│   │   ├── vision_service.py # Sarvam Document Intelligence
│   │   ├── template_parser.py# DOCX to HTML
│   │   ├── fill_service.py   # Template HTML filling
│   │   └── export_service.py # PDF/DOCX export
│   ├── models/schemas.py     # Data models
│   ├── requirements.txt
│   └── .env                  # SARVAM_API_KEY
│
└── README.md
```

## Setup

### Prerequisites
- Node.js 18+
- Python 3.10+
- `pip` installed
- Sarvam AI API key

### Backend
1. Open a terminal and change to the backend folder:
   ```bash
   cd backend
   ```
2. Install Python dependencies:
   ```bash
   pip install --break-system-packages -r requirements.txt
   ```
3. Create a `.env` file in `backend/` and add your Sarvam API key:
   ```bash
   SARVAM_API_KEY=your_api_key_here
   ```
4. Start the backend service:
   ```bash
   python -m backend.app
   ```
5. The backend should run on `http://localhost:5050`.

### Frontend (Development)
1. Open a new terminal and change to the frontend folder:
   ```bash
   cd frontend
   ```
2. Install Node dependencies:
   ```bash
   npm install
   ```
3. Start the frontend dev server:
   ```bash
   npm run dev
   ```
4. Open the URL shown in the terminal (usually `http://localhost:5173`).

### Run the App Locally
- Start the backend first on `http://localhost:5050`.
- Then start the frontend dev server.
- Use the browser URL from the Vite output to access the app.

### Production Build
1. Build the frontend:
   ```bash
   cd frontend
   npm run build
   ```
2. Run the backend so it can serve the built frontend from `frontend/dist`:
   ```bash
   cd ../backend
   python -m backend.app
   ```
3. Open `http://localhost:5050` in your browser.

## Supported Languages

Hindi, Bengali, Tamil, Telugu, Marathi, Gujarati, Kannada, Malayalam, Punjabi, Odia, Assamese, Urdu, Sanskrit, Nepali, Dogri, Bodo, Konkani, Maithili, Sindhi, Kashmiri, Manipuri, Santali

## Key Features

- **Phone-mockup UI** — mobile-first design with 440x800px shell
- **Dual mapping engine** — bbox-based positional matching + order/content heuristics
- **Skip rules** — automatically skips numbers-only, already-English, and blank fields
- **Translation caching** — avoids re-translating identical text
- **Parallel translation** — concurrent API calls for speed
- **DOCX format fidelity** — preserves fonts, borders, colors from original templates
