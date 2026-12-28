// Game Review in the player's browser, so a review costs the server nothing but the
// review plan (no searching). Falls back to the server's review when this browser
// cannot run it, or the core is not part of this build.
import { gameAPI } from '../services/api';

// Built by `npm run build:core` (and in the Docker image); absent in other builds.
const cores = import.meta.glob('./*.wasm', { query: '?url', import: 'default', eager: true }) as Record<string, string>;
const coreUrl = Object.values(cores)[0];

export const browserReviewAvailable = Boolean(coreUrl) && typeof WebAssembly === 'object' && typeof Worker === 'function';

export type ReviewData = { analyses: unknown[]; calibration: string; search_version?: string; evaluation_version?: string };

/** Reviews the game here; `onAnalysis` gets each move's analysis as it is ready (index 0
 *  is the start position). Rejects if the browser cannot, so the caller can ask the server. */
export async function reviewInBrowser(
  game: { sessionId?: string; archiveGameId?: number },
  onAnalysis: (index: number, analysis: unknown) => void,
  cancelled: () => boolean,
): Promise<ReviewData> {
  if (!browserReviewAvailable) throw new Error('browser review unavailable');
  const plan = game.archiveGameId != null
    ? await gameAPI.archivedReviewPlan(game.archiveGameId)
    : await gameAPI.reviewPlan(game.sessionId!);
  const worker = new Worker(new URL('./reviewWorker.ts', import.meta.url), { type: 'module' });
  const analyses: unknown[] = [];
  try {
    await new Promise<void>((resolve, reject) => {
      const poll = window.setInterval(() => { if (cancelled()) { window.clearInterval(poll); reject(new Error('cancelled')) } }, 250);
      worker.onmessage = (event: MessageEvent) => {
        const message = event.data;
        if (message.type === 'analysis') { analyses[message.index] = message.analysis; onAnalysis(message.index, message.analysis) }
        else if (message.type === 'done') { window.clearInterval(poll); resolve() }
        else { window.clearInterval(poll); reject(new Error(message.message)) }
      };
      worker.onerror = event => { window.clearInterval(poll); reject(new Error(event.message)) };
      worker.postMessage({ url: coreUrl, plan });
    });
  } finally {
    worker.terminate();
  }
  const [searchVersion, evaluationVersion] = plan.config.slice(-2).map(String);
  return { analyses, calibration: plan.calibration, search_version: searchVersion, evaluation_version: evaluationVersion };
}
