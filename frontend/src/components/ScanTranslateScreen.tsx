import { useEffect, useState, useRef } from 'react';
import { fetchTemplates, scanAndTranslate, downloadScanPdf, ScanTranslateResult, ConfidenceDetail } from '../api/client';

interface Props {
  onBack: () => void;
  showToast: (msg: string, type?: '' | 'success' | 'error') => void;
  showLoading: (show: boolean, text?: string) => void;
}

const LANGUAGES = [
  { code: 'hi-IN', name: 'Hindi (\u0939\u093F\u0928\u094D\u0926\u0940)' },
  { code: 'bn-IN', name: 'Bengali (\u09AC\u09BE\u0982\u09B2\u09BE)' },
  { code: 'ta-IN', name: 'Tamil (\u0BA4\u0BAE\u0BBF\u0BB4\u0BCD)' },
  { code: 'te-IN', name: 'Telugu (\u0C24\u0C46\u0C32\u0C41\u0C17\u0C41)' },
  { code: 'mr-IN', name: 'Marathi (\u092E\u0930\u093E\u0920\u0940)' },
  { code: 'gu-IN', name: 'Gujarati (\u0A97\u0AC1\u0A9C\u0AB0\u0ABE\u0AA4\u0AC0)' },
  { code: 'kn-IN', name: 'Kannada (\u0C95\u0CA8\u0CCD\u0CA8\u0CA1)' },
  { code: 'ml-IN', name: 'Malayalam (\u0D2E\u0D32\u0D2F\u0D3E\u0D33\u0D02)' },
  { code: 'pa-IN', name: 'Punjabi (\u0A2A\u0A70\u0A1C\u0A3E\u0A2C\u0A40)' },
  { code: 'od-IN', name: 'Odia (\u0B13\u0B21\u0B3F\u0B06)' },
  { code: 'as-IN', name: 'Assamese (\u0985\u09B8\u09AE\u09C0\u09AF\u09BC\u09BE)' },
  { code: 'ur-IN', name: 'Urdu (\u0627\u0631\u062F\u0648)' },
  { code: 'sa-IN', name: 'Sanskrit (\u0938\u0902\u0938\u094D\u0915\u0943\u0924\u092E\u094D)' },
  { code: 'ne-IN', name: 'Nepali (\u0928\u0947\u092A\u093E\u0932\u0940)' },
  { code: 'doi-IN', name: 'Dogri (\u0921\u094B\u0917\u0930\u0940)' },
  { code: 'brx-IN', name: 'Bodo (\u092C\u0921\u093C\u094B)' },
  { code: 'kok-IN', name: 'Konkani (\u0915\u094B\u0902\u0915\u0923\u0940)' },
  { code: 'mai-IN', name: 'Maithili (\u092E\u0948\u0925\u093F\u0932\u0940)' },
  { code: 'sd-IN', name: 'Sindhi (\u0633\u0646\u068C\u064A)' },
  { code: 'ks-IN', name: 'Kashmiri (\u06A9\u0631\u0634\u0633\u0631)' },
  { code: 'mni-IN', name: 'Manipuri (\u092E\u0948\u0924\u0948\u0932\u094B\u0928\u094D)' },
  { code: 'sat-IN', name: 'Santali (\u1C65\u1C76\u1C62\u1C63\u1C77\u1C61)' },
];

interface Template {
  name: string;
  display_name: string;
}

const CONFIDENCE_COLORS: Record<string, string> = {
  high: '#16a34a',
  medium: '#d97706',
  low: '#dc2626',
};

const CONFIDENCE_ICONS: Record<string, string> = {
  high: 'check_circle',
  medium: 'warning',
  low: 'error',
};

const METHOD_LABELS: Record<string, string> = {
  anchor: 'Anchor Text Match',
  bbox: 'Position Match',
  content: 'Content Pattern',
  order: 'Reading Order',
  sequential: 'Sequential (fallback)',
};

export default function ScanTranslateScreen({ onBack, showToast, showLoading }: Props) {
  const [templates, setTemplates] = useState<Template[]>([]);
  const [language, setLanguage] = useState('hi-IN');
  const [selectedTemplate, setSelectedTemplate] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<ScanTranslateResult | null>(null);
  const [showConfidenceDetails, setShowConfidenceDetails] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const cameraInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    fetchTemplates().then(setTemplates).catch(() => {});
  }, []);

  const handleFileSelected = (f: File | null) => {
    if (!f) return;
    setFile(f);
  };

  const handleClearFile = () => {
    setFile(null);
    setResult(null);
    setShowConfidenceDetails(false);
    if (fileInputRef.current) fileInputRef.current.value = '';
    if (cameraInputRef.current) cameraInputRef.current.value = '';
  };

  const handleProcess = async () => {
    if (!file) { showToast('Please upload a file first', 'error'); return; }
    if (!selectedTemplate) { showToast('Please select a template', 'error'); return; }

    showLoading(true, 'Processing document with Sarvam Vision...');
    try {
      const res = await scanAndTranslate(file, language, selectedTemplate);
      setResult(res);
      if (res.confidence_summary?.low > 0) {
        showToast(`Translation complete — ${res.confidence_summary.low} field(s) need review`, 'success');
      } else {
        showToast('Translation complete', 'success');
      }
    } catch (err: any) {
      showToast(err.message, 'error');
    } finally {
      showLoading(false);
    }
  };

  const handleDownload = async () => {
    if (!result) { showToast('No translated content', 'error'); return; }
    showLoading(true, 'Generating PDF...');
    try {
      const blob = await downloadScanPdf(result.translated_html, file?.name?.replace(/\.[^.]+$/, '') || 'scanned_document', selectedTemplate || '', result.job_id);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${file?.name?.replace(/\.[^.]+$/, '') || 'scanned_document'}_translated.pdf`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      showToast('PDF downloaded', 'success');
    } catch (err: any) {
      showToast(err.message, 'error');
    } finally {
      showLoading(false);
    }
  };

  const confidence = result?.confidence_summary;
  const details = result?.confidence_details;
  const detailEntries = details ? Object.entries(details) : [];

  return (
    <div className="mob-screen">
      <div className="mob-app-header">
        <button className="mob-nav-btn mob-nav-btn--light" onClick={onBack}>
          <span className="material-icons-round">arrow_back_ios</span>
        </button>
        <div className="mob-app-title">
          <span className="mob-app-name">Scan & Translate</span>
          <span className="mob-app-sub">Upload a filled form to translate</span>
        </div>
      </div>

      <div className="scan-body">
        <div className="scan-field">
          <label className="scan-label">Language of filled form</label>
          <select className="scan-select" value={language} onChange={e => setLanguage(e.target.value)}>
            {LANGUAGES.map(l => (
              <option key={l.code} value={l.code}>{l.name}</option>
            ))}
          </select>
        </div>

        <div className="scan-field">
          <label className="scan-label">Original template used</label>
          <div className="scan-template-picker">
            <div className="scan-template-list">
              {templates.length === 0 ? (
                <div className="scan-template-empty">No templates uploaded yet.</div>
              ) : (
                templates.map(t => (
                  <div
                    key={t.name}
                    className={`scan-template-item ${selectedTemplate === t.name ? 'selected' : ''}`}
                    onClick={() => setSelectedTemplate(t.name)}
                  >
                    <div className="scan-template-item-icon">
                      <span className="material-icons-round">
                        {t.name.endsWith('.pdf') ? 'picture_as_pdf' : 'description'}
                      </span>
                    </div>
                    <div className="scan-template-item-body">
                      <span className="scan-template-item-name">{t.display_name}</span>
                      <span className="scan-template-item-sub">{t.name.endsWith('.pdf') ? 'PDF' : 'DOCX'} Template</span>
                    </div>
                    <div className="scan-template-item-check">
                      <span className="material-icons-round">check</span>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>

        <div className={`scan-upload-area ${file ? 'has-file' : ''}`}>
          <input ref={fileInputRef} type="file" accept=".pdf,.png,.jpg,.jpeg" style={{ display: 'none' }}
            onChange={e => handleFileSelected(e.target.files?.[0] || null)} />
          <input ref={cameraInputRef} type="file" accept="image/*" capture="environment" style={{ display: 'none' }}
            onChange={e => handleFileSelected(e.target.files?.[0] || null)} />

          {!file ? (
            <div className="scan-upload-placeholder">
              <span className="material-icons-round scan-upload-icon">cloud_upload</span>
              <p className="scan-upload-text">Tap to upload scanned PDF or photo</p>
              <small className="scan-upload-hint">Supports PDF, PNG, JPG (max 10 pages)</small>
              <div className="scan-upload-actions">
                <label className="scan-upload-btn" onClick={() => fileInputRef.current?.click()}>
                  <span className="material-icons-round">upload_file</span>
                  Upload File
                </label>
                <label className="scan-upload-btn scan-upload-btn--camera" onClick={() => cameraInputRef.current?.click()}>
                  <span className="material-icons-round">photo_camera</span>
                  Take Photo
                </label>
              </div>
            </div>
          ) : (
            <div className="scan-file-info">
              <span className="material-icons-round">description</span>
              <span className="scan-file-name">{file.name}</span>
              <button className="scan-file-remove" onClick={handleClearFile}>
                <span className="material-icons-round">close</span>
              </button>
            </div>
          )}
        </div>

        <button
          className="scan-process-btn"
          disabled={!file || !selectedTemplate}
          onClick={handleProcess}
        >
          <span className="material-icons-round">auto_awesome</span>
          Process & Translate
        </button>

        {result && (
          <div className="scan-results">
            <div className="scan-results-header">
              <span className="material-icons-round">check_circle</span>
              <span>Translation Complete</span>
            </div>

            {/* Confidence Summary */}
            {confidence && (
              <div className="scan-confidence-summary" style={{
                display: 'flex', gap: '12px', padding: '12px 16px',
                background: '#f8fafc', borderRadius: '8px', margin: '12px 0',
                border: '1px solid #e2e8f0', flexWrap: 'wrap', alignItems: 'center',
              }}>
                <span style={{ fontSize: '13px', color: '#64748b', fontWeight: 500 }}>
                  Mapping Confidence:
                </span>
                <span style={{ fontSize: '13px', color: CONFIDENCE_COLORS.high, fontWeight: 600 }}>
                  <span className="material-icons-round" style={{ fontSize: '14px', verticalAlign: 'middle' }}>check_circle</span>
                  {' '}{confidence.high} high
                </span>
                <span style={{ fontSize: '13px', color: CONFIDENCE_COLORS.medium, fontWeight: 600 }}>
                  <span className="material-icons-round" style={{ fontSize: '14px', verticalAlign: 'middle' }}>warning</span>
                  {' '}{confidence.medium} medium
                </span>
                <span style={{ fontSize: '13px', color: CONFIDENCE_COLORS.low, fontWeight: 600 }}>
                  <span className="material-icons-round" style={{ fontSize: '14px', verticalAlign: 'middle' }}>error</span>
                  {' '}{confidence.low} low
                </span>
                {confidence.low > 0 && (
                  <button
                    onClick={() => setShowConfidenceDetails(!showConfidenceDetails)}
                    style={{
                      marginLeft: 'auto', fontSize: '12px', color: '#3b82f6',
                      background: 'none', border: 'none', cursor: 'pointer', fontWeight: 600,
                    }}
                  >
                    {showConfidenceDetails ? 'Hide details' : 'Review low confidence'}
                  </button>
                )}
              </div>
            )}

            {/* Confidence Details (collapsible) */}
            {showConfidenceDetails && detailEntries.length > 0 && (
              <div className="scan-confidence-details" style={{
                background: '#fff', borderRadius: '8px', border: '1px solid #e2e8f0',
                overflow: 'hidden', marginBottom: '12px',
              }}>
                <div style={{ padding: '12px 16px', borderBottom: '1px solid #e2e8f0', fontWeight: 600, fontSize: '13px', color: '#374151' }}>
                  Field Mapping Details
                </div>
                {detailEntries.map(([placeholder, detail]) => (
                  <div key={placeholder} style={{
                    padding: '10px 16px', borderBottom: '1px solid #f1f5f9',
                    display: 'flex', flexDirection: 'column', gap: '4px',
                    borderLeft: `3px solid ${CONFIDENCE_COLORS[detail.confidence]}`,
                  }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <span style={{ fontSize: '12px', color: '#64748b', fontFamily: 'monospace' }}>{placeholder}</span>
                      <span style={{
                        fontSize: '11px', padding: '2px 8px', borderRadius: '9999px',
                        background: `${CONFIDENCE_COLORS[detail.confidence]}15`,
                        color: CONFIDENCE_COLORS[detail.confidence],
                        fontWeight: 600, textTransform: 'uppercase',
                      }}>
                        {detail.confidence}
                      </span>
                    </div>
                    <div style={{ display: 'flex', gap: '8px', fontSize: '13px', flexWrap: 'wrap' }}>
                      <span style={{ color: '#9ca3af' }}>OCR:</span>
                      <span style={{ color: '#374151' }}>{detail.original_text}</span>
                      <span style={{ color: '#9ca3af' }}>{'\u2192'}</span>
                      <span style={{ color: '#374151', fontWeight: 500 }}>{detail.translated_text}</span>
                    </div>
                    <div style={{ fontSize: '11px', color: '#9ca3af' }}>
                      via {METHOD_LABELS[detail.match_method] || detail.match_method}
                    </div>
                  </div>
                ))}
              </div>
            )}

            {/* Template Registry Info */}
            {result.template_registry && (
              <div style={{
                fontSize: '12px', color: '#94a3b8', padding: '4px 0',
              }}>
                Template: {result.template_registry.total_placeholders} placeholders detected,
                {' '}{result.template_registry.matched_fields} fields matched
              </div>
            )}

            <div className="scan-preview-container" dangerouslySetInnerHTML={{ __html: result.translated_html }} />
            <button className="scan-download-btn" onClick={handleDownload}>
              <span className="material-icons-round">download</span>
              Download Translated PDF
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
