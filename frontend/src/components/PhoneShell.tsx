import { ReactNode, useEffect, useState } from 'react';

interface Props {
  children: ReactNode;
}

export default function PhoneShell({ children }: Props) {
  const [time, setTime] = useState('');

  useEffect(() => {
    const update = () => {
      const now = new Date();
      setTime(now.getHours().toString().padStart(2, '0') + ':' + now.getMinutes().toString().padStart(2, '0'));
    };
    update();
    const interval = setInterval(update, 10000);
    return () => clearInterval(interval);
  }, []);

  return (
    <div className="phone-shell">
      <div className="status-bar">
        <span className="status-time">{time}</span>
        <div className="status-icons">
          <span className="material-icons-round">signal_cellular_alt</span>
          <span className="material-icons-round">wifi</span>
          <span className="material-icons-round">battery_full</span>
        </div>
      </div>
      {children}
    </div>
  );
}
