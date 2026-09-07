import React from 'react';
import ReactDOM from 'react-dom/client';
import './views/App.css';
import App from './App';
import AppErrorBoundary from './views/AppErrorBoundary';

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
