const API_BASE = '';

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${url}`, options);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ error: 'Request failed' }));
    throw new Error(err.error || `HTTP ${res.status}`);
  }
  return res.json();
}

export async function fetchTemplates(): Promise<{ name: string; display_name: string }[]> {
  return request('/api/templates');
}

export async function uploadTemplate(file: File): Promise<{ name: string; display_name: string }> {
  const fd = new FormData();
  fd.append('file', file);
  const res = await fetch('/api/templates/upload', { method: 'POST', body: fd });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ error: 'Upload failed' }));
    throw new Error(err.error);
  }
  return res.json();
}

export async function deleteTemplate(name: string): Promise<void> {
  await request(`/api/templates/${encodeURIComponent(name)}`, { method: 'DELETE' });
}

export async function parseTemplate(templateName: string): Promise<{ html: string; template_name: string; parsed_id?: string }> {
  return request('/api/parse-template', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ template_name: templateName }),
  });
}

export async function translateMap(texts: Record<string, string>, sourceLang = 'auto'): Promise<{ translations: Record<string, string> }> {
  return request('/api/translate-map', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ texts, source_lang: sourceLang }),
  });
}

export async function exportPreview(html: string, format: string, title: string, templateName = '', translationMap: Record<string, string> = {}): Promise<Blob> {
  const res = await fetch('/api/export-preview', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ html, format, title, template_name: templateName, translation_map: translationMap }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ error: 'Export failed' }));
    throw new Error(err.error);
  }
  return res.blob();
}

export async function getTemplateHtml(name: string): Promise<{ html: string }> {
  return request(`/api/templates/${encodeURIComponent(name)}/html`);
}

export interface ConfidenceDetail {
  original_text: string;
  translated_text: string;
  confidence: 'high' | 'medium' | 'low';
  match_method: 'anchor' | 'bbox' | 'content' | 'order' | 'sequential';
}

export interface ScanTranslateResult {
  job_id: string;
  translated_html: string;
  status: string;
  translation_map: Record<string, string>;
  confidence_summary: { total: number; high: number; medium: number; low: number };
  confidence_details: Record<string, ConfidenceDetail>;
  template_registry: { total_placeholders: number; matched_fields: number };
}

export async function scanAndTranslate(file: File, language: string, templateName: string): Promise<ScanTranslateResult> {
  const fd = new FormData();
  fd.append('file', file);
  fd.append('language', language);
  fd.append('template_name', templateName);
  const res = await fetch('/api/scan-translate', { method: 'POST', body: fd });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ error: 'Processing failed' }));
    throw new Error(err.error);
  }
  return res.json();
}

export async function downloadScanPdf(html: string, title: string, templateName: string, jobId = ''): Promise<Blob> {
  const res = await fetch('/api/scan-translate/download', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ html, title, template_name: templateName, job_id: jobId }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ error: 'PDF generation failed' }));
    throw new Error(err.error);
  }
  return res.blob();
}
