import { useEffect, useState } from 'react';
import { demoAuth, getAccessToken } from '../../services/api.js';
import DemoAccessPage from '../../pages/DemoAccessPage.jsx';

export default function DemoGate({ children }) {
  const [authenticated, setAuthenticated] = useState(() => !!getAccessToken());
  useEffect(() => {
    const clear = () => setAuthenticated(false);
    window.addEventListener('demo:unauthorized', clear);
    return () => window.removeEventListener('demo:unauthorized', clear);
  }, []);
  if (demoAuth && !authenticated) {
    return <DemoAccessPage onAuthenticated={() => setAuthenticated(true)} />;
  }
  return children;
}
