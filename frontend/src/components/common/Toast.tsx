import { useEffect } from 'react';

interface Props {
  message: string;
  type: '' | 'success' | 'error';
  visible: boolean;
}

export default function Toast({ message, type, visible }: Props) {
  return (
    <div className={`toast ${type} ${visible ? 'show' : ''}`}>
      {message}
    </div>
  );
}
