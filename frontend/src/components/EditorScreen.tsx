import { useEffect, useRef, useState } from 'react';
import { parseTemplate, translateMap, exportPreview } from '../api/client';

interface Props {
  onBack: () => void;
  templateName: string | null;
  showToast: (msg: string, type?: '' | 'success' | 'error') => void;
  showLoading: (show: boolean, text?: string) => void;
}

declare global {
  interface Window {
    CKEDITOR: any;
  }
}

export default function EditorScreen({ onBack, templateName, showToast, showLoading }: Props) {
  const editorRef = useRef<HTMLDivElement>(null);
  const ckRef = useRef<any>(null);
  const [translatedHtml, setTranslatedHtml] = useState<string | null>(null);
  const [previewHtml, setPreviewHtml] = useState<string | null>(null);
  const [translationMap, setTranslationMap] = useState<Record<string, string>>({});
  const [activeTab, setActiveTab] = useState<'editor' | 'preview'>('editor');
  const [docTitle, setDocTitle] = useState('Untitled Document');
  const [originalHtml, setOriginalHtml] = useState<string | null>(null);
  const editorReady = useRef(false);
  const pendingTemplate = useRef<string | null>(null);

  useEffect(() => {
    initCKEditor();
    return () => {
      if (ckRef.current) {
        try { ckRef.current.destroy(); } catch {}
        ckRef.current = null;
      }
    };
  }, []);

  useEffect(() => {
    if (templateName) {
      if (editorReady.current && ckRef.current) {
        loadTemplate(templateName);
      } else {
        pendingTemplate.current = templateName;
      }
    }
  }, [templateName]);

  const initCKEditor = async () => {
    if (!editorRef.current || !window.CKEDITOR) return;
    if (ckRef.current) {
      try { await ckRef.current.destroy(); } catch {}
      ckRef.current = null;
    }

    const {
      ClassicEditor,
      Essentials,
      Bold, Italic, Underline, Strikethrough,
      Heading, Paragraph,
      FontColor, FontBackgroundColor, FontSize, FontFamily,
      Alignment,
      List, ListProperties,
      Table, TableToolbar, TableProperties, TableCellProperties, TableColumnResize,
      Image, ImageBlock, ImageInline, ImageResize, ImageStyle, ImageToolbar,
      ImageTextAlternative,
      Link,
      BlockQuote,
      GeneralHtmlSupport,
    } = window.CKEDITOR;

    const el = editorRef.current;
    el.innerHTML = '';

    const editor = await ClassicEditor.create(el, {
      plugins: [
        Essentials,
        Bold, Italic, Underline, Strikethrough,
        Heading, Paragraph,
        FontColor, FontBackgroundColor, FontSize, FontFamily,
        Alignment,
        List, ListProperties,
        Table, TableToolbar, TableProperties, TableCellProperties, TableColumnResize,
        Image, ImageBlock, ImageInline, ImageResize, ImageStyle, ImageToolbar,
        ImageTextAlternative,
        Link, BlockQuote,
        GeneralHtmlSupport,
      ],
      toolbar: {
        items: [
          'undo', 'redo', '|',
          'heading', '|',
          'fontFamily', 'fontSize', '|',
          'bold', 'italic', 'underline', 'strikethrough', '|',
          'fontColor', 'fontBackgroundColor', '|',
          'alignment', '|',
          'bulletedList', 'numberedList', '|',
          'insertTable', '|',
          'blockQuote', '|',
          'link',
        ],
        shouldNotGroupWhenFull: false,
      },
      table: {
        contentToolbar: ['tableColumn', 'tableRow', 'mergeTableCells', 'tableProperties', 'tableCellProperties'],
      },
      image: {
        toolbar: ['imageStyle:inline', 'imageStyle:block', '|', 'imageTextAlternative'],
      },
      htmlSupport: {
        allow: [{ name: /.*/, attributes: true, classes: true, styles: true }],
      },
      initialData: '',
      placeholder: '\u0905\u092A\u0928\u0940 \u092D\u093E\u0937\u093E \u092E\u0947\u0902 \u092F\u0939\u093E\u0901 \u0932\u093F\u0916\u0947\u0902... (Write here in your language...)',
    });

    const editable = editor.ui.view.editable.element;
    editable.style.setProperty('overflow', 'visible', 'important');
    editable.style.setProperty('height', 'auto', 'important');
    editable.style.setProperty('max-height', 'none', 'important');
    editable.style.setProperty('min-height', '300px', 'important');

    ckRef.current = editor;
    editorReady.current = true;

    if (pendingTemplate.current) {
      const t = pendingTemplate.current;
      pendingTemplate.current = null;
      loadTemplate(t);
    }
  };

  const loadTemplate = async (name: string) => {
    showLoading(true, 'Loading template...');
    try {
      const result = await parseTemplate(name);
      if (ckRef.current) {
        ckRef.current.setData(result.html);
        setOriginalHtml(result.html);
        setDocTitle(name.replace('.docx', '').replace('.pdf', ''));
        setTimeout(() => {
          const editable = ckRef.current.ui.view.editable.element;
          _reapplyInlineStyles(editable, result.html);
        }, 300);
      }
    } catch (err: any) {
      showToast(err.message, 'error');
    } finally {
      showLoading(false);
    }
  };

  function mergeStyles(base: string, override: string): string {
    const parse = (s: string) => {
      const m: Record<string, string> = {};
      for (const part of s.split(';')) {
        const idx = part.indexOf(':');
        if (idx > 0) m[part.slice(0, idx).trim()] = part.slice(idx + 1).trim();
      }
      return m;
    };
    const merged = { ...parse(base), ...parse(override) };
    return Object.entries(merged).filter(([k, v]) => k && v).map(([k, v]) => `${k}:${v}`).join(';');
  }

  function reapplySpanStyles(targetEl: Element, origEl: Element) {
    if (!targetEl || !origEl) return;
    const origSpans = origEl.querySelectorAll('span[style]');
    const targetSpans = targetEl.querySelectorAll('span');
    if (origSpans.length === 0) return;

    if (origSpans.length === targetSpans.length) {
      for (let si = 0; si < origSpans.length; si++) {
        const origSpanStyle = origSpans[si].getAttribute('style');
        if (origSpanStyle && targetSpans[si]) {
          const existing = targetSpans[si].getAttribute('style') || '';
          targetSpans[si].setAttribute('style', mergeStyles(existing, origSpanStyle));
        }
      }
      return;
    }

    const origSpanMap: { text: string; style: string }[] = [];
    for (const os of origSpans) {
      const text = os.textContent?.trim();
      if (text) origSpanMap.push({ text, style: os.getAttribute('style') || '' });
    }
    for (const ts of targetSpans) {
      const text = ts.textContent?.trim();
      if (!text) continue;
      const match = origSpanMap.find(o => o.text === text);
      if (match?.style) {
        const existing = ts.getAttribute('style') || '';
        ts.setAttribute('style', mergeStyles(existing, match.style));
      }
    }

    if (targetSpans.length === 0 && origSpans.length > 0) {
      if (targetEl.textContent?.trim() === origEl.textContent?.trim()) {
        targetEl.innerHTML = origEl.innerHTML;
      }
    }
  }

  function _reapplyInlineStyles(targetContainer: Element, originalHtml: string) {
    const originalContainer = document.createElement('div');
    originalContainer.innerHTML = originalHtml;

    const targetTables = targetContainer.querySelectorAll('table');
    const originalTables = originalContainer.querySelectorAll('table');

    for (let ti = 0; ti < Math.min(targetTables.length, originalTables.length); ti++) {
      const tTarget = targetTables[ti];
      const tOrig = originalTables[ti];
      if (tOrig.getAttribute('style')) tTarget.setAttribute('style', tOrig.getAttribute('style')!);

      const targetRows = tTarget.querySelectorAll(':scope > tbody > tr, :scope > thead > tr, :scope > tr');
      const origRows = tOrig.querySelectorAll(':scope > tbody > tr, :scope > thead > tr, :scope > tr');

      for (let ri = 0; ri < Math.min(targetRows.length, origRows.length); ri++) {
        if (origRows[ri].getAttribute('style')) targetRows[ri].setAttribute('style', origRows[ri].getAttribute('style')!);

        const targetCells = targetRows[ri].querySelectorAll(':scope > td, :scope > th');
        const origCells = origRows[ri].querySelectorAll(':scope > td, :scope > th');

        for (let ci = 0; ci < Math.min(targetCells.length, origCells.length); ci++) {
          if (origCells[ci].getAttribute('style')) targetCells[ci].setAttribute('style', origCells[ci].getAttribute('style')!);

          const origParas = origCells[ci].querySelectorAll('p');
          const targetParas = targetCells[ci].querySelectorAll('p');
          for (let pi = 0; pi < Math.min(targetParas.length, origParas.length); pi++) {
            const origPStyle = origParas[pi].getAttribute('style');
            if (origPStyle) {
              const existingP = targetParas[pi].getAttribute('style') || '';
              targetParas[pi].setAttribute('style', mergeStyles(existingP, origPStyle));
            }
            reapplySpanStyles(targetParas[pi], origParas[pi]);
          }
        }
      }
    }

    const blockSelector = 'p, h1, h2, h3, h4, h5, h6';
    const getTopBlocks = (container: Element) => {
      const blocks: Element[] = [];
      for (const el of container.querySelectorAll(blockSelector)) {
        if (!el.closest('table')) blocks.push(el);
      }
      return blocks;
    };

    const targetBlocks = getTopBlocks(targetContainer);
    const origBlocks = getTopBlocks(originalContainer);

    for (let bi = 0; bi < Math.min(targetBlocks.length, origBlocks.length); bi++) {
      const origStyle = origBlocks[bi].getAttribute('style');
      if (origStyle) {
        const existing = targetBlocks[bi].getAttribute('style') || '';
        targetBlocks[bi].setAttribute('style', mergeStyles(existing, origStyle));
      }
      reapplySpanStyles(targetBlocks[bi], origBlocks[bi]);
    }
  }

  const hasIndicScript = (text: string) => /[\u0900-\u097F\u0980-\u09FF\u0A00-\u0A7F\u0A80-\u0AFF\u0B00-\u0B7F\u0B80-\u0BFF\u0C00-\u0C7F\u0C80-\u0CFF\u0D00-\u0D7F\u0600-\u06FF]/.test(text);

  const generatePreview = async () => {
    if (!ckRef.current) { showToast('No editor loaded', 'error'); return; }
    const sourceHtml = ckRef.current.getData();
    if (!sourceHtml?.trim()) { showToast('No content to translate', 'error'); return; }

    showLoading(true, 'Translating to English...');
    try {
      const container = document.createElement('div');
      container.innerHTML = sourceHtml;

      if (originalHtml) {
        _reapplyInlineStyles(container, originalHtml);
      }

      const textMap: Record<string, string> = {};
      const nodeRefs: { key: string; node: Text }[] = [];
      let idx = 0;

      function collectTextNodes(el: Element) {
        for (const node of el.childNodes) {
          if (node.nodeType === Node.TEXT_NODE) {
            const text = node.textContent?.trim() || '';
            if (text && hasIndicScript(text)) {
              const key = `n${idx++}`;
              textMap[key] = text;
              nodeRefs.push({ key, node: node as Text });
            }
          } else if (node.nodeType === Node.ELEMENT_NODE) {
            collectTextNodes(node as Element);
          }
        }
      }
      collectTextNodes(container);

      if (!Object.keys(textMap).length) {
        showToast('No text content to translate.', 'error');
        showLoading(false);
        return;
      }

      const result = await translateMap(textMap);
      const map: Record<string, string> = {};
      for (const key of Object.keys(textMap)) {
        if (result.translations[key] && textMap[key] !== result.translations[key]) {
          map[textMap[key]] = result.translations[key];
        }
      }
      setTranslationMap(map);

      for (const { key, node } of nodeRefs) {
        if (result.translations[key]) {
          const leading = node.textContent?.match(/^\s*/)?.[0] || '';
          const trailing = node.textContent?.match(/\s*$/)?.[0] || '';
          node.textContent = leading + result.translations[key] + trailing;
        }
      }

      const html = container.innerHTML;
      setTranslatedHtml(html);
      setPreviewHtml(html);
      setActiveTab('preview');
      showToast('Preview generated', 'success');
    } catch (err: any) {
      showToast(err.message, 'error');
    } finally {
      showLoading(false);
    }
  };

  const handleExport = async (format: string, type: 'original' | 'translated') => {
    const html = type === 'translated' ? translatedHtml : ckRef.current?.getData();
    if (!html) { showToast('No content to export', 'error'); return; }

    showLoading(true, format === 'pdf' ? 'Generating PDF...' : 'Generating DOCX...');
    try {
      const blob = await exportPreview(html, format, docTitle, templateName || '', translationMap);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${docTitle}_${type === 'translated' ? 'english' : 'original'}.${format}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      showToast('Downloaded', 'success');
    } catch (err: any) {
      showToast(err.message, 'error');
    } finally {
      showLoading(false);
    }
  };

  return (
    <div id="screen-editor" className="visible">
      <div className="mob-nav-bar">
        <button className="mob-nav-btn" onClick={onBack}>
          <span className="material-icons-round">arrow_back_ios</span>
        </button>
        <input
          type="text"
          className="mob-doc-title"
          value={docTitle}
          onChange={e => setDocTitle(e.target.value)}
          placeholder="Document title..."
        />
        <div className="mob-nav-actions">
          <div className="export-dropdown">
            <button className="mob-nav-btn" onClick={() => {
              const menu = document.getElementById('export-menu');
              menu?.classList.toggle('open');
            }}>
              <span className="material-icons-round">ios_share</span>
            </button>
            <div className="dropdown-menu" id="export-menu">
              <button onClick={() => handleExport('docx', 'original')}>
                <span className="material-icons-round">description</span>
                Original (DOCX)
              </button>
              <button onClick={() => handleExport('docx', 'translated')}>
                <span className="material-icons-round">translate</span>
                English (DOCX)
              </button>
              <button onClick={() => handleExport('pdf', 'translated')}>
                <span className="material-icons-round">picture_as_pdf</span>
                English (PDF)
              </button>
            </div>
          </div>
        </div>
      </div>

      <div className="mob-tab-bar">
        <button className={`mob-tab ${activeTab === 'editor' ? 'active' : ''}`} onClick={() => setActiveTab('editor')}>
          <span className="material-icons-round">edit_note</span>
          <span>Editor</span>
        </button>
        <button className={`mob-tab ${activeTab === 'preview' ? 'active' : ''}`} onClick={() => setActiveTab('preview')}>
          <span className="material-icons-round">visibility</span>
          <span>Preview</span>
          {previewHtml && <span className="mob-tab-badge">EN</span>}
        </button>
      </div>

      <div className="workspace">
        <div className={`ws-pane ${activeTab !== 'editor' ? 'hidden' : ''}`}>
          <div className="pane-header">
            <span className="material-icons-round" style={{ fontSize: 15, color: 'var(--primary)' }}>language</span>
            <span className="lang-badge">Auto-detect</span>
            <span className="mob-lang-hint">Write in any Indian language</span>
          </div>
          <div className="editor-wrapper">
            <div ref={editorRef} id="ckeditor-editor"></div>
          </div>
        </div>

        <div className={`ws-pane ${activeTab !== 'preview' ? 'hidden' : ''}`}>
          <div className="pane-header">
            <span className="mob-preview-lang-tag">English</span>
            {previewHtml && <span className="preview-status" style={{ marginLeft: 8 }}>Updated just now</span>}
            {previewHtml && (
              <div className="preview-export-btns">
                <button className="preview-export-btn" onClick={() => handleExport('docx', 'translated')}>
                  <span className="material-icons-round">description</span>DOCX
                </button>
                <button className="preview-export-btn" onClick={() => handleExport('pdf', 'translated')}>
                  <span className="material-icons-round">picture_as_pdf</span>PDF
                </button>
              </div>
            )}
          </div>
          <div className="preview-wrapper">
            {previewHtml ? (
              <div className="preview-content active" dangerouslySetInnerHTML={{ __html: previewHtml }} />
            ) : (
              <div className="preview-placeholder">
                <div className="mob-placeholder-icon">
                  <span className="material-icons-round">translate</span>
                </div>
                <p>Click "Generate Preview" to translate to English.</p>
                <small>Write in any Indian language, then click the button below.</small>
              </div>
            )}
          </div>
        </div>
      </div>

      <div className="mob-action-bar">
        <button className="mob-action-btn" onClick={generatePreview}>
          <span className="material-icons-round">auto_awesome</span>
          Generate Preview
        </button>
      </div>
    </div>
  );
}
