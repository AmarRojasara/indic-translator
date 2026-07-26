interface Props {
  visible: boolean;
  text: string;
}

export default function LoadingOverlay({ visible, text }: Props) {
  return (
    <div className={`loading-overlay ${visible ? 'active' : ''}`}>
      <div className="mob-loading-card">
        <div className="loading-spinner"></div>
        <p>{text}</p>
      </div>
    </div>
  );
}
