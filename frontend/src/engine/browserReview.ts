// Game Review, Studio and the eval bar in the player's browser (core.ts), so they cost
// the server only small requests that do no searching: a game's review plan, a Studio
// position in the core's form. Each function rejects if the browser cannot do the work,
// and the caller then asks the server, as before.
import { gameAPI, ReviewPlan } from '../services/api';
import { Core, coreAvailable, historyInput, judgeSetup, Cancelled } from './core';

export const browserReviewAvailable = coreAvailable;
export { Cancelled };

export type Game = { sessionId?: string; archiveGameId?: number };
export type ReviewData = { analyses: unknown[]; calibration: string; search_version?: string; evaluation_version?: string };

const gameKey = (game: Game) => game.archiveGameId != null ? `archive:${game.archiveGameId}` : `session:${game.sessionId}`;
const plans = new Map<string, Promise<ReviewPlan>>();

/** A finished game's review plan, fetched once. */
function planFor(game: Game): Promise<ReviewPlan> {
  const key = gameKey(game);
  let plan = plans.get(key);
  if (!plan) {
    plan = game.archiveGameId != null ? gameAPI.archivedReviewPlan(game.archiveGameId) : gameAPI.reviewPlan(game.sessionId!);
    plan.catch(() => plans.delete(key));
    plans.set(key, plan);
  }
  return plan;
}

const apply = (keys: Set<string>, step: { add: string[]; remove: string[] }) => {
  const next = new Set(keys);
  step.remove.forEach(k => next.delete(k));
  step.add.forEach(k => next.add(k));
  return next;
};

/** The repetition history at each position of a plan. */
function histories(plan: ReviewPlan): Set<string>[] {
  const out: Set<string>[] = [];
  let keys = new Set<string>();
  for (const step of plan.positions) { keys = apply(keys, step); out.push(keys) }
  return out;
}

export type Pass = 'first' | 'refined' | 'final';

/** Reviews the game here; `onAnalysis` gets each analysis as it is ready (index 0 is the
 *  start position). `pass`: the quick first pass (the plan's `config`), the deeper second
 *  (`refined_config`) or the third (`final_config`); `only`: the moves to grade (1-based,
 *  as the analyses are indexed), every move when left out.
 *
 *  Every search starts from empty tables ("exact"), so a move's grade does not depend on
 *  which moves were searched before it, and the moves are shared out between several
 *  cores, leaving one free so Studio stays responsive. */
export async function reviewInBrowser(game: Game, onAnalysis: (index: number, analysis: unknown) => void,
                                      cancelled: () => boolean, pass: Pass = 'first', only?: number[]): Promise<ReviewData> {
  if (!coreAvailable) throw new Error('browser review unavailable');
  const plan = await planFor(game);
  const config = pass === 'final' ? plan.final_config : pass === 'refined' ? plan.refined_config : plan.config;
  if (!config) throw new Error(`no ${pass} settings`);
  const keys = histories(plan);
  const setup = judgeSetup({ profile: plan.profile, config });
  const table = 'exact';
  const moves = only ? only.map(index => index - 1).filter(i => i >= 0 && i < plan.plies.length)
                     : plan.plies.map((_, i) => i);
  const workers = Math.max(1, Math.min(4, (navigator.hardwareConcurrency || 2) - 1));
  const cores = Array.from({ length: Math.min(workers, moves.length) }, () => new Core());
  const analyses: unknown[] = [];
  let next = 0;
  const grade = async (core: Core) => {
    while (next < moves.length) {
      const i = moves[next++];
      if (cancelled()) throw new Cancelled();
      const ply = plan.plies[i];
      const reply = (await core.run([
        historyInput(keys[i]), historyInput(keys[i + 1], 'afterhistory'),
        `grade judge ${table} ${ply.move} ${+ply.book} ${+ply.recapture} ${+ply.attacked} ` +
          `${plan.positions[i].position} ${plan.positions[i + 1].position}`,
      ].join('\n'), setup)).split('\n');
      const [before, after] = reply.slice(2);
      if (!after?.startsWith('{') || !before.startsWith('{')) throw new Error(`core: ${reply.slice(2).join(' ')}`);
      if (i === 0 && !only) { analyses[0] = JSON.parse(before); onAnalysis(0, analyses[0]) }
      analyses[i + 1] = JSON.parse(after);
      onAnalysis(i + 1, analyses[i + 1]);
    }
  };
  try {
    await Promise.all(cores.map(grade));
  } finally {
    cores.forEach(core => core.stop());
  }
  const [searchVersion, evaluationVersion] = config.slice(-2).map(String);
  return { analyses, calibration: plan.calibration, search_version: searchVersion, evaluation_version: evaluationVersion };
}

type Graded = { move_quality?: { classification?: string } };
const FIRST_PASS_DOUBTS = ['mistake', 'blunder'];

/** The moves the third pass grades again (1-based): those the second pass graded as
 *  one of the plan's `final_grades`, and those the first pass called a Mistake or
 *  Blunder. Empty when the plan has no third pass. */
export async function doubtfulMoves(game: Game, first: Record<number, Graded>, refined: Record<number, Graded>) {
  const plan = await planFor(game);
  if (!plan.final_config || !plan.final_grades) return [];
  const grade = (analysis?: Graded) => analysis?.move_quality?.classification ?? '';
  return plan.plies.map((_, i) => i + 1).filter(index =>
    plan.final_grades!.includes(grade(refined[index])) || FIRST_PASS_DOUBTS.includes(grade(first[index])));
}

// ---- Studio and the eval bar --------------------------------------------------------

const studio = new Core();
/** The server's time per depth for Studio searches (_interactive_analysis_budget). */
const BUDGET_MS: Record<number, number> = { 1: 180, 2: 450, 3: 1200, 4: 2500, 5: 5000 };

async function search(position: string, history: Iterable<string>, depth: number,
                      settings: { profile: string; config: (string | number)[] }, signal?: AbortSignal) {
  const level = Math.max(1, Math.min(5, depth));
  const reply = await studio.run(`${historyInput(history)}\nanalyzejson judge ${level} 5 0 - fixed ${position} ${BUDGET_MS[level]}`,
                                 judgeSetup(settings), signal);
  const json = reply.split('\n')[1];
  if (!json?.startsWith('{')) throw new Error(`core: ${reply}`);
  return JSON.parse(json);
}

/** A recorded position of a finished game (its `ply`), analyzed here. The result has no
 *  engine_state: `positionState` gets it when the player branches from this position. */
export async function analyzeRecordedPly(game: Game, depth: number, ply: number, signal?: AbortSignal) {
  if (!coreAvailable) throw new Error('core unavailable');
  const plan = await planFor(game);
  if (ply < 0 || ply >= plan.positions.length) throw new Error('ply outside the plan');
  return search(plan.positions[ply].position, histories(plan)[ply], depth, plan, signal);
}

export const positionState = (game: Game, ply: number) =>
  game.archiveGameId != null ? gameAPI.archivedPositionState(game.archiveGameId, ply) : gameAPI.positionState(game.sessionId!, ply);

/** Positional reasons for move `ply` of a game (the server's move_notes; no search). */
export const moveNotes = (game: Game, ply: number) =>
  game.archiveGameId != null ? gameAPI.archivedMoveNotes(game.archiveGameId, ply) : gameAPI.moveNotes(game.sessionId!, ply);

type StudioPosition = Parameters<typeof gameAPI.labPosition>[0];
const converted = new Map<string, Promise<Awaited<ReturnType<typeof gameAPI.labPosition>>>>();

/** A Studio position analyzed here; the server only converts it to the core's form. */
export async function analyzeStudioPosition(position: StudioPosition, depth: number, signal?: AbortSignal) {
  if (!coreAvailable) throw new Error('core unavailable');
  const { depth: _depth, analysis_key: _key, ...body } = position as StudioPosition & { depth?: number; analysis_key?: string };
  const key = JSON.stringify(body);
  let core = converted.get(key);
  if (!core) {
    core = gameAPI.labPosition(body);
    core.catch(() => converted.delete(key));
    if (converted.size >= 64) converted.delete(converted.keys().next().value!);
    converted.set(key, core);
  }
  const ready = await core;
  if (signal?.aborted) throw new Cancelled();
  return search(ready.position, ready.history, depth, ready, signal);
}

// ---- Explanations -------------------------------------------------------------------

export type Change = { type: 'lost' | 'became' | 'appeared' | 'poisoned'; color: 'white' | 'black'; country: string;
                       piece: string; square: string; was?: string };
export type Step = { move: { from: string; to: string; notation: string }; color: 'white' | 'black'; piece: string;
                     changes: Change[]; winner: 'white' | 'black' | null };
type Squares = { from: string; to: string };

const explainer = new Core();
const line = (moves: Squares[]) => moves.map(m => `${m.from}${m.to}`).join(',') || '-';

/** What the played move and the lines around it do on the board (the core's `explain`):
 *  `played` is the move then the opponent's best reply line; `best` the line the engine
 *  preferred, both from the position before move `index` (1-based, as in the analyses). */
export async function explainMove(game: Game, index: number, best: Squares[], reply: Squares[]) {
  if (!coreAvailable) throw new Error('core unavailable');
  const plan = await planFor(game);
  const before = plan.positions[index - 1]?.position, played = plan.plies[index - 1]?.move;
  if (!before || !played) throw new Error('ply outside the plan');
  const out = (await explainer.run(`explain ${before} ${played.slice(0, 4)}${reply.length ? ',' : ''}${line(reply)}\n` +
                                   `explain ${before} ${line(best)}`)).split('\n');
  if (!out[0]?.startsWith('[') || !out[1]?.startsWith('[')) throw new Error(`core: ${out.join(' ')}`);
  return { played: JSON.parse(out[0]) as Step[], best: JSON.parse(out[1]) as Step[] };
}
