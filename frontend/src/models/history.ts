import { GameSession, HistoryEntry } from './game';

/**
 * The live stream leaves out board snapshots it has already sent on this
 * connection (see _trim_history on the server). Put them back from the
 * session we already hold. Returns null if a snapshot cannot be found, so
 * the caller can fetch the full session instead.
 */
export function withFullHistory(updated: GameSession, previous: GameSession | null): GameSession | null {
  const history = updated.game_state?.move_history;
  if (!history || history.every(entry => entry.pieces)) return updated;
  const known = previous?.session_id === updated.session_id ? previous.game_state?.move_history ?? [] : [];
  const filled: HistoryEntry[] = [];
  for (let i = 0; i < history.length; i++) {
    const entry = history[i];
    if (entry.pieces) { filled.push(entry); continue; }
    const mine = known[i];
    if (!mine?.pieces || mine.notation !== entry.notation) return null;
    filled.push({ ...entry, pieces: mine.pieces });
  }
  return { ...updated, game_state: { ...updated.game_state!, move_history: filled } };
}
