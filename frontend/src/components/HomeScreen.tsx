import { useEffect, useState, useRef } from 'react';
import { fetchTemplates, uploadTemplate, deleteTemplate } from '../api/client';

interface Props {
  onOpenFill: () => void;
  onOpenScan: () => void;
  onOpenPrint: () => void;
  showToast: (msg: string, type?: '' | 'success' | 'error') => void;
  showLoading: (show: boolean, text?: string) => void;
}

interface Template {
  name: string;
  display_name: string;
}

export default function HomeScreen({ onOpenFill, onOpenScan, onOpenPrint, showToast, showLoading }: Props) {
  const [templates, setTemplates] = useState<Template[]>([]);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const load = async () => {
    try {
      const t = await fetchTemplates();
      setTemplates(t);
    } catch {
      showToast('Failed to load templates', 'error');
    }
  };

  useEffect(() => { load(); }, []);

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    e.target.value = '';
    showLoading(true, 'Uploading template...');
    try {
      await uploadTemplate(file);
      showToast('Template uploaded', 'success');
      await load();
    } catch (err: any) {
      showToast(err.message, 'error');
    } finally {
      showLoading(false);
    }
  };

  const handleDelete = async (name: string) => {
    if (!confirm(`Delete "${name.replace('.docx', '').replace('.pdf', '')}"?`)) return;
    showLoading(true, 'Deleting...');
    try {
      await deleteTemplate(name);
      showToast('Template deleted', 'success');
      await load();
    } catch (err: any) {
      showToast(err.message, 'error');
    } finally {
      showLoading(false);
    }
  };

  return (
    <div className="mob-screen">
      <div className="mob-app-header">
        <div className="mob-app-logo">
          <span className="material-icons-round">translate</span>
        </div>
        <div className="mob-app-title">
          <span className="mob-app-name">Indic Translator</span>
          <span className="mob-app-sub">Multilingual Document Authoring</span>
        </div>
      </div>

      <div className="mob-hero">
        <p className="mob-hero-label">Write in your language</p>
        <p className="mob-hero-desc">Upload a DOCX or PDF template, start fresh, or scan a filled form</p>
      </div>

      <div className="mob-mode-cards">
        <div className="mob-mode-card" onClick={onOpenFill}>
          <div className="mob-mode-icon">
            <span className="material-icons-round">edit_note</span>
          </div>
          <span className="mob-mode-label">Fill Digitally</span>
          <span className="mob-mode-desc">Type in your language</span>
        </div>
        <div className="mob-mode-card" onClick={onOpenScan}>
          <div className="mob-mode-icon mob-mode-icon--scan">
            <span className="material-icons-round">document_scanner</span>
          </div>
          <span className="mob-mode-label">Scan & Translate</span>
          <span className="mob-mode-desc">Upload filled form</span>
        </div>
        <div className="mob-mode-card" onClick={onOpenPrint}>
          <div className="mob-mode-icon mob-mode-icon--print">
            <span className="material-icons-round">print</span>
          </div>
          <span className="mob-mode-label">Print Template</span>
          <span className="mob-mode-desc">Edit & print blank form</span>
        </div>
      </div>

      <div className="mob-section-label">
        <span className="material-icons-round">folder_open</span>
        My Templates
        <div className="mob-section-actions">
          <button className="mob-upload-btn" onClick={() => fileInputRef.current?.click()}>
            <span className="material-icons-round">upload_file</span>
            Upload
          </button>
        </div>
      </div>
      <input ref={fileInputRef} type="file" accept=".docx,.pdf" style={{ display: 'none' }} onChange={handleUpload} />

      <div className="mob-templates-list">
        {templates.length === 0 ? (
          <p style={{ textAlign: 'center', color: 'var(--text-muted)', padding: '32px 20px', fontSize: 13 }}>
            No templates yet. Upload a .docx file to get started.
          </p>
        ) : (
          templates.map(t => (
            <div key={t.name} className="template-card">
              <div className="template-card-icon">
                <span className="material-icons-round">
                  {t.name.endsWith('.pdf') ? 'picture_as_pdf' : 'description'}
                </span>
              </div>
              <div className="template-card-body">
                <span className="template-name">{t.display_name}</span>
                <span className="template-card-sub">
                  {t.name.endsWith('.pdf') ? 'PDF Template' : 'DOCX Template'}
                </span>
              </div>
              <button className="template-delete-btn" onClick={(e) => { e.stopPropagation(); handleDelete(t.name); }}>
                <span className="material-icons-round">delete_outline</span>
              </button>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
