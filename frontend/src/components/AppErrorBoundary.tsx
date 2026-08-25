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
    // A tab left open across a Render deployment can still point at a hashed
    // lazy chunk from the previous build.  Recover once automatically while
    // retaining the current route and active-game credentials.  The marker is
    // specific to the missing asset, so a genuine repeat failure still reaches
    // the diagnostic screen instead of creating a reload loop.
    if (/Failed to fetch dynamically imported module|Importing a module script failed|Loading chunk .* failed/i.test(error.message)) {
      const marker = `worldchess_chunk_recovery:${error.message}`;
      if (!sessionStorage.getItem(marker)) {
        sessionStorage.setItem(marker, new Date().toISOString());
        window.location.reload();
      }
    }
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
