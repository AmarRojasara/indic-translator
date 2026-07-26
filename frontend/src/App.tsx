import { useState, useCallback, useRef } from 'react';
import PhoneShell from './components/PhoneShell';
import HomeScreen from './components/HomeScreen';
import FillDigitallyScreen from './components/FillDigitallyScreen';
import ScanTranslateScreen from './components/ScanTranslateScreen';
import PrintTemplateScreen from './components/PrintTemplateScreen';
import EditorScreen from './components/EditorScreen';
import LoadingOverlay from './components/common/LoadingOverlay';
import Toast from './components/common/Toast';

export type Screen = 'home' | 'fill' | 'scan' | 'print' | 'editor';

interface ToastState {
  message: string;
  type: '' | 'success' | 'error';
  visible: boolean;
}

export default function App() {
  const [screen, setScreen] = useState<Screen>('home');
  const [toast, setToast] = useState<ToastState>({ message: '', type: '', visible: false });
  const [loading, setLoading] = useState(false);
  const [loadingText, setLoadingText] = useState('Loading...');
  const [editorTemplate, setEditorTemplate] = useState<string | null>(null);
  const toastTimer = useRef<number>(0);

  const showToast = useCallback((message: string, type: '' | 'success' | 'error' = '') => {
    clearTimeout(toastTimer.current);
    setToast({ message, type, visible: true });
    toastTimer.current = window.setTimeout(() => setToast(prev => ({ ...prev, visible: false })), 3000);
  }, []);

  const showLoading = useCallback((show: boolean, text?: string) => {
    if (text) setLoadingText(text);
    setLoading(show);
  }, []);

  const openEditor = useCallback((templateName: string | null) => {
    setEditorTemplate(templateName);
    setScreen('editor');
  }, []);

  const goBack = useCallback(() => {
    setScreen('home');
    setEditorTemplate(null);
  }, []);

  return (
    <PhoneShell>
      {screen === 'home' && (
        <HomeScreen
          onOpenFill={() => setScreen('fill')}
          onOpenScan={() => setScreen('scan')}
          onOpenPrint={() => setScreen('print')}
          showToast={showToast}
          showLoading={showLoading}
        />
      )}
      {screen === 'fill' && (
        <FillDigitallyScreen
          onBack={() => setScreen('home')}
          onOpenEditor={openEditor}
          showToast={showToast}
          showLoading={showLoading}
        />
      )}
      {screen === 'scan' && (
        <ScanTranslateScreen
          onBack={() => setScreen('home')}
          showToast={showToast}
          showLoading={showLoading}
        />
      )}
      {screen === 'print' && (
        <PrintTemplateScreen
          onBack={() => setScreen('home')}
          showToast={showToast}
          showLoading={showLoading}
        />
      )}
      {screen === 'editor' && (
        <EditorScreen
          onBack={goBack}
          templateName={editorTemplate}
          showToast={showToast}
          showLoading={showLoading}
        />
      )}
      <Toast message={toast.message} type={toast.type} visible={toast.visible} />
      <LoadingOverlay visible={loading} text={loadingText} />
    </PhoneShell>
  );
}
