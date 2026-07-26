import { useEffect, useState, useRef, useCallback } from 'react';
import { fetchTemplates, getTemplateHtml } from '../api/client';

interface Props {
  onBack: () => void;
  showToast: (msg: string, type?: '' | 'success' | 'error') => void;
  showLoading: (show: boolean, text?: string) => void;
}

interface Template {
  name: string;
  display_name: string;
}

export default function PrintTemplateScreen({ onBack, showToast, showLoading }: Props) {
  const [templates, setTemplates] = useState<Template[]>([]);
  const [selectedTemplate, setSelectedTemplate] = useState<string | null>(null);
  const [html, setHtml] = useState<string | null>(null);
  const [textsToRemove, setTextsToRemove] = useState<Set<string>>(new Set());
  const previewRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    fetchTemplates().then(setTemplates).catch(() => {});
  }, []);

  const handleSelectTemplate = async (name: string) => {
    setSelectedTemplate(name);
    setTextsToRemove(new Set());
    showLoading(true, 'Loading template preview...');
    try {
      const result = await getTemplateHtml(name);
      setHtml(result.html);
    } catch (err: any) {
      showToast(err.message, 'error');
    } finally {
      showLoading(false);
    }
  };

  useEffect(() => {
    if (!html || !previewRef.current) return;
    const container = previewRef.current;
    const BLOCK_TAGS = new Set(['p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li', 'td', 'th', 'div']);

    function closestBlock(node: Node): Element | null {
      let el = node.nodeType === Node.TEXT_NODE ? (node as Text).parentElement : node as Element;
      while (el && el !== container) {
        if (BLOCK_TAGS.has(el.tagName.toLowerCase())) return el;
        el = el.parentElement;
      }
      return null;
    }

    const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT, {
      acceptNode: (node) => node.textContent?.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT,
    });

    const textNodes: Text[] = [];
    let n: Text | null;
    while ((n = walker.nextNode() as Text | null)) textNodes.push(n);

    const keyMap = new Map<Text, string>();
    const blockTextCache = new Map<Element, string>();
    textNodes.forEach(tn => {
      const block = closestBlock(tn);
      if (!block) { keyMap.set(tn, tn.textContent?.trim() || ''); return; }
      if (!blockTextCache.has(block)) blockTextCache.set(block, block.textContent?.trim() || '');
      keyMap.set(tn, blockTextCache.get(block)!);
    });

    textNodes.forEach(tn => {
      const key = keyMap.get(tn) || tn.textContent?.trim() || '';
      const span = document.createElement('span');
      span.className = 'print-text-node';
      span.textContent = tn.textContent;
      span.dataset.pk = key;
      span.title = 'Click to mark for removal';
      span.addEventListener('click', (e) => {
        e.stopPropagation();
        setTextsToRemove(prev => {
          const next = new Set(prev);
          if (next.has(key)) {
            next.delete(key);
            span.classList.remove('print-text-marked');
          } else {
            next.add(key);
            span.classList.add('print-text-marked');
          }
          return next;
        });
      });
      tn.parentNode?.replaceChild(span, tn);
    });
  }, [html]);

  const handleDownload = async () => {
    if (!selectedTemplate || !html) return;
    showLoading(true, 'Generating PDF...');
    try {
      const cleanedHtml = html;
      const res = await fetch(`/api/templates/${encodeURIComponent(selectedTemplate)}/print`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ texts_to_remove: [...textsToRemove] }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ error: 'PDF generation failed' }));
        throw new Error(err.error);
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${selectedTemplate.replace('.docx', '')}_blank.pdf`;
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

  return (
    <div className="mob-screen">
      <div className="mob-app-header">
        <button className="mob-nav-btn mob-nav-btn--light" onClick={onBack}>
          <span className="material-icons-round">arrow_back_ios</span>
        </button>
        <div className="mob-app-title">
          <span className="mob-app-name">Print Template</span>
          <span className="mob-app-sub">Tap text to remove, then download</span>
        </div>
      </div>

      <div className="print-body">
        <div className="print-hint">
          <span className="material-icons-round" style={{ fontSize: 16, verticalAlign: 'middle' }}>touch_app</span>
          {' '}Tap any example text to mark it for removal
        </div>

        <div className="scan-field">
          <label className="scan-label">Select template</label>
          <div className="scan-template-list">
            {templates.map(t => (
              <div
                key={t.name}
                className={`scan-template-item ${selectedTemplate === t.name ? 'selected' : ''}`}
                onClick={() => handleSelectTemplate(t.name)}
              >
                <div className="scan-template-item-icon">
                  <span className="material-icons-round">description</span>
                </div>
                <div className="scan-template-item-body">
                  <span className="scan-template-item-name">{t.display_name}</span>
                  <span className="scan-template-item-sub">DOCX Template</span>
                </div>
                <div className="scan-template-item-check">
                  <span className="material-icons-round">check</span>
                </div>
              </div>
            ))}
          </div>
        </div>

        {textsToRemove.size > 0 && (
          <div className="print-selected-wrap">
            <div className="print-selected-label">Texts to remove:</div>
            <div className="print-chips">
              {[...textsToRemove].map(t => (
                <span key={t} className="print-chip">
                  {t}
                  <button className="print-chip-remove" onClick={() => {
                    setTextsToRemove(prev => {
                      const next = new Set(prev);
                      next.delete(t);
                      return next;
                    });
                    const spans = previewRef.current?.querySelectorAll(`.print-text-node[data-pk="${CSS.escape(t)}"]`);
                    spans?.forEach(s => s.classList.remove('print-text-marked'));
                  }}>
                    <span className="material-icons-round">close</span>
                  </button>
                </span>
              ))}
            </div>
          </div>
        )}

        <div className="print-preview-area">
          {html ? (
            <div ref={previewRef} className="print-preview-content" dangerouslySetInnerHTML={{ __html: html }} />
          ) : (
            <div className="print-preview-placeholder">
              <span className="material-icons-round" style={{ fontSize: 40, color: 'var(--text-muted)' }}>description</span>
              <p style={{ color: 'var(--text-muted)', fontSize: 13, marginTop: 8 }}>Select a template to preview</p>
            </div>
          )}
        </div>

        <button className="scan-process-btn" disabled={!html} onClick={handleDownload}>
          <span className="material-icons-round">download</span>
          Download PDF
        </button>
      </div>
    </div>
  );
}
