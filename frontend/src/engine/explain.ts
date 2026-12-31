// Game Review's sentences: why a move got its grade, from what the moves around it do
// on the board (browserReview.explainMove, the core's `explain`). Plain facts only:
// what the move or the engine's line takes, loses, poisons or wins.
import type { Change, Step } from './browserReview';

const VALUE: Record<string, number> = { pawn: 1, knight: 3, bishop: 3, rook: 5, queen: 9, king: 0 };

/** What a country calls the piece. */
export function pieceName(country: string, piece: string) {
  if (country === 'USA' && piece === 'rook') return 'tank';
  if (country === 'FRANCE' && piece === 'king') return 'Napoléon';
  if (country === 'VATICAN_CITY' && piece === 'king') return 'Pope';
  return piece;
}

const named = (c: Change) => pieceName(c.country, c.piece);
const a = (word: string) => word === 'Napoléon' ? word : `${/^[aeiou]/i.test(word) ? 'an' : 'a'} ${word}`;
const list = (words: string[]) => words.length < 2 ? words.join('') : `${words.slice(0, -1).join(', ')} and ${words[words.length - 1]}`;
const their = (c: Change, me: string) => c.color === me ? 'your' : 'the';
/** Pieces lost to one side over some steps, largest first, as "a knight and two pawns". */
function losses(steps: Step[], side: string) {
  const lost = steps.flatMap(s => s.changes).filter(c => c.type === 'lost' && c.color === side && c.piece !== 'king');
  return { value: lost.reduce((sum, c) => sum + VALUE[c.piece], 0), words: group(lost, a) };
}
/** Pieces, largest first, counted: "your knight and two pawns" (`one` words a single piece). */
function group(pieces: Change[], one: (name: string) => string) {
  const counts = new Map<string, number>();
  [...pieces].sort((x, y) => VALUE[y.piece] - VALUE[x.piece]).forEach(c => counts.set(named(c), (counts.get(named(c)) ?? 0) + 1));
  const number = ['', '', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight'];
  return list([...counts].map(([name, n]) => n === 1 ? one(name) : `${number[n] ?? n} ${name}s`));
}
/** The material one side comes out ahead over some steps (pawns). */
const balance = (steps: Step[], side: string) =>
  losses(steps, side === 'white' ? 'black' : 'white').value - losses(steps, side).value;

/** What one move does, in a clause: "takes the bishop on c4", "loses your queen by France's rule". */
function effects(step: Step, me: string) {
  const parts: string[] = [];
  const taken = step.changes.filter(c => c.type === 'lost' && c.color !== step.color);
  const own = step.changes.filter(c => c.type === 'lost' && c.color === step.color);
  const whose = (owner: string) => owner === me ? 'your' : step.color === owner ? 'its' : 'the';
  if (taken.length === 1) parts.push(`takes ${their(taken[0], me)} ${named(taken[0])} on ${taken[0].square}`);
  else if (taken.length > 1) parts.push(`takes ${whose(taken[0].color)} ${group(taken, name => name)}`);
  if (own.length) parts.push(`${taken.length ? 'gives up' : 'loses'} ${whose(step.color)} ${group(own, name => name)}`);
  for (const c of step.changes) {
    if (c.type === 'became') parts.push(`turns ${their(c, me)} ${pieceName(c.country, c.was ?? '')} on ${c.square} into ${a(named(c))}`);
    if (c.type === 'poisoned') parts.push(`leaves ${their(c, me)} ${named(c)} on ${c.square} poisoned`);
  }
  return list(parts);
}

/** "the knight on d5" style description of what the best line wins, or of its first move. */
function bestClause(best: Step[], me: string) {
  if (!best.length) return '';
  const first = best[0];
  const win = best.find(s => s.winner)?.winner;
  if (win === me) return `${first.move.notation} was better: it leads to a forced win`;
  const gain = balance(best.slice(0, 4), me);
  const now = effects(first, me);
  if (now) return `${first.move.notation} was better: it ${now}`;
  if (gain >= 1) return `${first.move.notation} was better: it wins ${losses(best.slice(0, 4), me === 'white' ? 'black' : 'white').words}`;
  return `${first.move.notation} was better`;
}

/** `chances`: the mover's winning chance (0..100) with the best move and after this one. */
type Quality = { classification: string; material_given_up?: number; chances?: { before: number; after: number } | null };

const pct = (x: number) => `${Math.round(x)}%`;
/** What the move does to the mover's winning chances, in a sentence, or ''. */
function chanceSentence(chances: Quality['chances'], grade: string) {
  if (!chances) return '';
  const { before, after } = chances;
  if (after >= 90 && before >= 90) return 'You were winning before this move and still are.';
  if (after <= 10 && before <= 10) return 'The position was already lost; this does not change that.';
  if (Math.abs(before - after) <= 2) return `Your winning chances stay at about ${pct(after)}.`;
  return `Your winning chances go from ${pct(before)} to ${pct(after)}.`;
}
/** What the line after a move wins or forces, as a clause for "It ...", or ''. */
function payoff(played: Step[], me: string) {
  if (played.slice(1).some(s => s.winner === me) || played[0]?.winner === me) return 'leads to a forced win';
  const gain = balance(played.slice(0, 5), me);
  if (gain >= 1) return `wins ${losses(played.slice(0, 5), me === 'white' ? 'black' : 'white').words} over the next few moves`;
  return '';
}

/** The sentences for a graded move, or '' when there is nothing specific to say.
 *  `played` is the move then the opponent's best reply line; `best` the engine's line.
 *  `notes`: what the move does positionally (the server's move_notes), said after what it
 *  does to the material and before any better move. */
export function explanation(quality: Quality, played: Step[], best: Step[], previousNotation?: string, notes: string[] = []) {
  const move = played[0];
  if (!move) return '';
  const me = move.color;
  const grade = quality.classification;
  const sentences: string[] = [];
  const own = effects(move, me);
  if (grade === 'brilliant') {
    const given = losses(played.slice(0, 3), me);
    sentences.push(given.words ? `This gives up ${given.words}, and the position is better for it.`
                               : 'This gives up material, and the position is better for it.');
    if (own) sentences.push(`It ${own}.`);
    return [...sentences, ...notes].join(' ');
  }
  if (grade === 'great') {
    sentences.push('The only move that kept your chances: every other move gave up much more.');
    if (own) sentences.push(`It ${own}.`);
    return [...sentences, ...notes].join(' ');
  }
  if (grade === 'miss') {
    sentences.push(`${previousNotation ? `${previousNotation} was` : 'Your opponent’s last move was'} a mistake, and this lets it go.`);
    const better = bestClause(best, me);
    if (better) sentences.push(`${better}.`);
    return sentences.join(' ');
  }
  const chance = chanceSentence(quality.chances, grade);
  if (grade === 'book') {
    sentences.push('A known opening move: strong players have played it here many times.');
    if (own) sentences.push(`It ${own}.`);
    return [...sentences, ...notes].join(' ');
  }
  if (grade === 'best') {
    const wins = payoff(played, me);
    sentences.push(wins === 'leads to a forced win' ? 'The engine’s top move: it leads to a forced win.' : 'The engine’s top move.');
    if (own) sentences.push(`It ${own}.`);
    if (wins && wins !== 'leads to a forced win' && !own.startsWith('takes')) sentences.push(`It ${wins}.`);
    if (chance && wins !== 'leads to a forced win') sentences.push(chance);
    return [...sentences, ...notes].join(' ');
  }
  if (grade === 'excellent' || grade === 'good') {
    const top = best[0]?.move.notation;
    sentences.push(grade === 'excellent'
      ? `Nearly as strong as the engine’s top move${top ? `, ${top}` : ''}.`
      : 'A reasonable move, but a stronger one was available.');
    if (own) sentences.push(`It ${own}.`);
    if (chance) sentences.push(chance);
    sentences.push(...notes);
    if (grade === 'good') {
      const better = bestClause(best, me);
      if (better && top !== move.move.notation) sentences.push(`${better}.`);
    }
    return sentences.join(' ');
  }
  if (!['inaccuracy', 'mistake', 'blunder'].includes(grade)) return '';
  if (own) sentences.push(`This ${own}.`);
  if (chance) sentences.push(chance);
  const reply = played.slice(1);
  const lostAt = reply.findIndex(s => s.winner && s.winner !== me);
  const answer = reply[0];
  if (lostAt >= 0) {
    sentences.push(lostAt === 0 ? `${answer.move.notation} then wins the game.`
                                : `It allows a forced win, starting with ${answer.move.notation}.`);
  } else if (answer) {
    // Only when the line leaves the mover behind: a reply that just completes a trade
    // explains nothing.
    const did = effects(answer, me);
    const down = -balance(played.slice(0, 5), me);
    if (down >= 1) sentences.push(did ? `${answer.move.notation} then ${did}.`
                                      : `After ${answer.move.notation}, you lose ${losses(played.slice(1, 5), me).words}.`);
  }
  const better = bestClause(best, me);
  if (better && best[0]?.move.notation !== move.move.notation) sentences.push(`${better}.`);
  return sentences.join(' ');
}
