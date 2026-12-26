import React from 'react';
import ReactDOM from 'react-dom/client';
import './views/App.css';
import App from './App';
import AppErrorBoundary from './views/AppErrorBoundary';
import { reloadForUpdate } from './services/freshness';

// Vite reports a chunk (or its CSS) that failed to load after a deploy.
window.addEventListener('vite:preloadError', event => {
  if (reloadForUpdate()) event.preventDefault();
});

const root = ReactDOM.createRoot(
  document.getElementById('root') as HTMLElement
);
root.render(
  <React.StrictMode>
    <AppErrorBoundary>
      <App />
    </AppErrorBoundary>
  </React.StrictMode>
);
