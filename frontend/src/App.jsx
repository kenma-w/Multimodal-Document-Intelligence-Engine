import WorkspacePage from './pages/WorkspacePage.jsx';
import DemoGate from './components/layout/DemoGate.jsx';

export default function App() {
  return (
    <DemoGate>
      <WorkspacePage />
    </DemoGate>
  );
}
