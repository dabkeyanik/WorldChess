/**
 * Keeping open tabs on the deployed version.
 *
 * Each deploy replaces the hashed files under /assets, and the old ones are
 * gone. A tab opened before a deploy still runs the old code, and the first
 * time it opens a lazily loaded screen (the game board, say) the file it asks
 * for no longer exists. These helpers reload such a tab instead of breaking.
 */
import React from 'react';

const RELOADED_AT_KEY = 'worldchess_reloaded_for_update_at';

/** Reload to pick up the new version, at most once a minute (no loops). */
export function reloadForUpdate(): boolean {
  try {
    const last = Number(sessionStorage.getItem(RELOADED_AT_KEY) || 0);
    if (Date.now() - last < 60_000) return false;
    sessionStorage.setItem(RELOADED_AT_KEY, String(Date.now()));
  } catch {
    // Storage blocked: still reload once; the guard above is best effort.
  }
  window.location.reload();
  return true;
}

/** React.lazy, but a screen whose file is gone reloads the page instead. */
export function lazyScreen<T extends React.ComponentType<any>>(
  load: () => Promise<{ default: T }>,
): React.LazyExoticComponent<T> {
  return React.lazy(() => load().catch(error => {
    // Never settle while the page reloads; if we already reloaded, fail as before.
    if (reloadForUpdate()) return new Promise<{ default: T }>(() => {});
    throw error;
  }));
}

const ENTRY_SCRIPT = /\/assets\/index-[\w-]+\.js/;

/** The entry script this page is running, or null in development. */
function runningBuild(): string | null {
  const script = document.querySelector<HTMLScriptElement>('script[type="module"][src*="/assets/index-"]');
  return script?.getAttribute('src')?.match(ENTRY_SCRIPT)?.[0] ?? null;
}

async function deployedBuild(): Promise<string | null> {
  try {
    const response = await fetch('/', { cache: 'no-store' });
    if (!response.ok) return null;
    return (await response.text()).match(ENTRY_SCRIPT)?.[0] ?? null;
  } catch {
    return null;  // offline or server waking up: try again later
  }
}

const CHECK_EVERY_MS = 5 * 60_000;
const IDLE_BEFORE_RELOAD_MS = 60_000;

/**
 * While mounted (the lobby only, never during a game), check every few
 * minutes and whenever the tab comes back into view whether a new version
 * is deployed. If so, reload at a quiet moment: while the tab is hidden, or
 * after a minute with no clicks or typing, so nobody loses what they were
 * doing.
 */
export function useReloadWhenOutdated(): void {
  React.useEffect(() => {
    const running = runningBuild();
    if (!running) return;  // development server: nothing to compare
    let outdated = false;
    let lastActivity = Date.now();

    const reloadIfQuiet = () => {
      if (!outdated) return;
      if (document.visibilityState === 'hidden' || Date.now() - lastActivity >= IDLE_BEFORE_RELOAD_MS) {
        reloadForUpdate();
      }
    };
    const check = async () => {
      if (outdated) return reloadIfQuiet();
      const deployed = await deployedBuild();
      if (deployed && deployed !== running) {
        outdated = true;
        reloadIfQuiet();
      }
    };
    const onActivity = () => { lastActivity = Date.now(); };
    const onVisibility = () => {
      if (document.visibilityState === 'visible') check();
      else reloadIfQuiet();
    };

    const checkTimer = window.setInterval(check, CHECK_EVERY_MS);
    const quietTimer = window.setInterval(reloadIfQuiet, 15_000);
    const activityEvents = ['pointerdown', 'keydown', 'wheel', 'touchstart'] as const;
    activityEvents.forEach(name => window.addEventListener(name, onActivity, { passive: true }));
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      window.clearInterval(checkTimer);
      window.clearInterval(quietTimer);
      activityEvents.forEach(name => window.removeEventListener(name, onActivity));
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, []);
}
