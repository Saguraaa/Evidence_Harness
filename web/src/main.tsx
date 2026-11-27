import React from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useStream } from './api/stream';
import { Sidebar } from './features/workspaces/Sidebar';
import { Chat } from './features/chat/Chat';
import { Analysis } from './features/analysis/Analysis';
import { Perf } from './features/perf/Perf';
import { useUI } from './ui';
import './app.css';
const client = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false, staleTime: 15_000 } },
});
function App() {
  useStream();
  const page = useUI((s) => s.page);
  return (
    <div className="app">
      <Sidebar />
      {page === 'chat' ? (
        <>
          <Chat />
          <Analysis />
        </>
      ) : (
        <Perf />
      )}
    </div>
  );
}
createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <QueryClientProvider client={client}>
      <App />
    </QueryClientProvider>
  </React.StrictMode>,
);
