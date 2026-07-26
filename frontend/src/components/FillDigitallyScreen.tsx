import { useEffect, useState } from 'react';
import { fetchTemplates } from '../api/client';
import { Screen } from '../App';

interface Props {
  onBack: () => void;
  onOpenEditor: (templateName: string | null) => void;
  showToast: (msg: string, type?: '' | 'success' | 'error') => void;
  showLoading: (show: boolean, text?: string) => void;
}

interface Template {
  name: string;
  display_name: string;
}

export default function FillDigitallyScreen({ onBack, onOpenEditor, showToast }: Props) {
  const [templates, setTemplates] = useState<Template[]>([]);

  useEffect(() => {
    fetchTemplates()
      .then(setTemplates)
      .catch(() => showToast('Failed to load templates', 'error'));
  }, []);

  return (
    <div className="mob-screen">
      <div className="mob-app-header">
        <button className="mob-nav-btn mob-nav-btn--light" onClick={onBack}>
          <span className="material-icons-round">arrow_back_ios</span>
        </button>
        <div className="mob-app-title">
          <span className="mob-app-name">Fill Digitally</span>
          <span className="mob-app-sub">Choose a template to fill</span>
        </div>
      </div>

      <div className="scan-body">
        <div className="mob-templates-list">
          {templates.length === 0 ? (
            <p style={{ textAlign: 'center', color: 'var(--text-muted)', padding: 20, fontSize: 13 }}>
              No templates yet. Upload one from the home screen.
            </p>
          ) : (
            templates.map(t => (
              <div key={t.name} className="template-card" style={{ cursor: 'pointer' }} onClick={() => onOpenEditor(t.name)}>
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
                <span className="material-icons-round" style={{ color: 'var(--primary)', fontSize: 18, marginLeft: 'auto' }}>chevron_right</span>
              </div>
            ))
          )}
        </div>
        <div className="mob-blank-row">
          <button className="mob-blank-btn" onClick={() => onOpenEditor(null)}>
            <span className="material-icons-round">add_circle_outline</span>
            <span>Blank Document</span>
          </button>
        </div>
      </div>
    </div>
  );
}
