import React from 'react';

interface State {
  error: Error | null;
  copied: boolean;
}

export default class AppErrorBoundary extends React.Component<React.PropsWithChildren, State> {
  state: State = { error: null, copied: false };

  static getDerivedStateFromError(error: Error): State {
    return { error, copied: false };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo) {
    console.error('World Chess UI crashed', error, info.componentStack);
  }

  private copyDiagnostic = async () => {
    const diagnostic = [
      `World Chess UI error: ${this.state.error?.message ?? 'Unknown error'}`,
      `URL: ${window.location.href}`,
      `Time: ${new Date().toISOString()}`,
      `Browser: ${navigator.userAgent}`,
    ].join('\n');
    await navigator.clipboard.writeText(diagnostic);
    this.setState({ copied: true });
  };

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <main className="fatal-error" role="alert">
        <div className="fatal-error-card">
          <h1>World Chess hit an unexpected error</h1>
          <p>Your active game is still stored. Reloading will attempt to reconnect to it.</p>
          <code>{this.state.error.message}</code>
          <div className="fatal-error-actions">
            <button onClick={() => window.location.reload()}>Reload and reconnect</button>
            <button onClick={this.copyDiagnostic}>
              {this.state.copied ? 'Diagnostic copied' : 'Copy diagnostic'}
            </button>
            <button onClick={() => { window.history.replaceState(null, '', '/'); window.location.reload(); }}>
              Return home
            </button>
          </div>
        </div>
      </main>
    );
  }
}
