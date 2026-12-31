import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { GamePiece } from '../models/game';
import { COUNTRY_DESCRIPTIONS } from '../models/countryDescriptions';
import { pieceAsset } from './pieceArt';
import useEscapeToClose from './useEscapeToClose';
import { piecesThatTravelled, slidePieces } from './boardMotion';
import { effectsOfMove, playEffects } from './boardEffects';
import './OpeningSchool.css';

/** Learn: each country's openings, taken from the opening book (see backend/scripts/build_openings.py). */

type Ply = { san: string; uci: string; eval: number; board: string; note: string; alts: string[]; blast: boolean };
type Variation = { at: number; plies: Ply[] };
type Game = { white: string; black: string; start: string; startEval: number; plies: Ply[]; variations?: Variation[] };
type Opening = { id: string; country: string; side: 'white' | 'black'; first: string; name: string; resembles: string | null; idea: string; games: string[] };
type Data = { openings: Opening[]; games: Record<string, Game> };

const TYPES: Record<string, 'pawn' | 'knight' | 'bishop' | 'rook' | 'queen' | 'king'> = { p: 'pawn', n: 'knight', b: 'bishop', r: 'rook', q: 'queen', k: 'king' };
const nameOf = (country: string) => COUNTRY_DESCRIPTIONS[country]?.name ?? country;
const squareAt = (index: number) => `${'abcdefgh'[index % 8]}${8 - Math.floor(index / 8)}`;
/** White's winning chance from the judge evaluation, as Game Review shows it. */
const whiteChance = (score: number) => 0.5 + 0.5 * Math.tanh(score / 13.5);
const moveLabel = (index: number, san: string) => (index % 2 === 0 ? `${index / 2 + 1}.${san}` : `${Math.floor(index / 2) + 1}…${san}`);
const opponentOf = (game: Game, side: 'white' | 'black') => (side === 'white' ? game.black : game.white);

function Board({ board, white, black, flipped, from, to, blast, small }: {
  board: string; white: string; black: string; flipped: boolean; from?: string; to?: string; blast?: boolean; small?: boolean;
}) {
  const cells = Array.from({ length: 64 }, (_, i) => (flipped ? 63 - i : i));
  // Stepping through a line slides the pieces that moved (boardMotion), as on the game board.
  const ref = useRef<HTMLDivElement>(null), shown = useRef<GamePiece[] | null>(null);
  useLayoutEffect(() => {
    const pieces = [...board].flatMap((ch, i) => ch && ch !== '.' ? [{ type: TYPES[ch.toLowerCase()], color: ch === ch.toUpperCase() ? 'white' : 'black', position: squareAt(i) } as GamePiece] : []);
    const before = shown.current;
    shown.current = pieces;
    if (!before || small) return;
    const parts = { square: '.learn-sq', piece: 'img' };
    slidePieces(ref.current, piecesThatTravelled(before, pieces), false, 170, parts);
    // A step forward (the move's piece was on `from` before): its country effects too.
    // An explosion has its own effect here (the .blast square).
    if (from && to && !blast && before.some(p => p.position === from)) {
      playEffects(ref.current, effectsOfMove(before, pieces, { from, to }, { white, black }),
                  p => pieceAsset(p, white, black), false, parts);
    }
  }, [board, small]);
  return (
    <div ref={ref} className={`learn-board${small ? ' learn-board--small' : ''}`} aria-label={small ? undefined : 'Opening position'} aria-hidden={small || undefined}>
      {cells.map(index => {
        const square = squareAt(index), ch = board[index], file = index % 8, rank = 7 - Math.floor(index / 8);
        const piece = ch && ch !== '.' ? { type: TYPES[ch.toLowerCase()], color: ch === ch.toUpperCase() ? 'white' as const : 'black' as const, position: square } : null;
        const marked = square === from || square === to;
        return (
          <div key={square} data-square={square} className={`learn-sq ${(file + rank) % 2 ? 'light' : 'dark'}${marked ? ' moved' : ''}${blast && square === to ? ' blast' : ''}`}>
            {piece && <img src={pieceAsset(piece, white, black)} alt={small ? '' : `${piece.color} ${piece.type} on ${square}`} />}
            {!small && (flipped ? rank === 7 : rank === 0) && <span className="learn-file">{'abcdefgh'[file]}</span>}
            {!small && (flipped ? file === 7 : file === 0) && <span className="learn-rank">{rank + 1}</span>}
          </div>
        );
      })}
    </div>
  );
}

function OpeningCard({ opening, data, onOpen }: { opening: Opening; data: Data; onOpen: () => void }) {
  const game = data.games[opening.games[0]];
  const shown = opening.side === 'white' ? 0 : 1;
  const ply = game.plies[shown];
  return (
    <button className="learn-card" onClick={onOpen}>
      <Board small board={ply.board} white={game.white} black={game.black} flipped={opening.side === 'black'} from={ply.uci.slice(0, 2)} to={ply.uci.slice(2, 4)} />
      <span className="learn-card-text">
        <strong>{opening.name}</strong>
        <span className={`learn-tag${opening.resembles ? '' : ' original'}`}>{opening.resembles ? `Like the ${opening.resembles}` : `Only ${nameOf(opening.country)} can play it`}</span>
        <small>{opening.side === 'white' ? `1.${opening.first}` : `1…${opening.first}`} · against {opening.games.length} {opening.games.length === 1 ? 'country' : 'countries'}</small>
      </span>
    </button>
  );
}

function OpeningLesson({ opening, data, onBack }: { opening: Opening; data: Data; onBack: () => void }) {
  const [gameKey, setGameKey] = useState(opening.games[0]);
  const game = data.games[gameKey] ?? data.games[opening.games[0]];
  const firstOwn = opening.side === 'white' ? 1 : 2;
  const [ply, setPly] = useState(firstOwn);
  // Variations that keep the opening's own first move, and the one being shown.
  const variations = useMemo(() => (game.variations ?? []).filter(v => v.at >= firstOwn), [game, firstOwn]);
  const [variationIndex, setVariationIndex] = useState<number | null>(null);
  const variation = variationIndex === null ? null : variations[variationIndex] ?? null;
  const plies = useMemo(() => (variation ? [...game.plies.slice(0, variation.at), ...variation.plies] : game.plies), [game, variation]);
  useEffect(() => { setGameKey(opening.games[0]); }, [opening]);
  useEffect(() => { setPly(Math.min(firstOwn, game.plies.length)); setVariationIndex(null); }, [game, firstOwn]);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.target as HTMLElement)?.tagName === 'INPUT') return;
      if (event.key === 'ArrowRight') setPly(p => Math.min(plies.length, p + 1));
      if (event.key === 'ArrowLeft') setPly(p => Math.max(0, p - 1));
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [plies]);

  const showVariation = (index: number) => { setVariationIndex(index); setPly(variations[index].at + 1); };
  const backToMain = () => { if (variation) setPly(p => Math.min(p, variation.at)); setVariationIndex(null); };
  // In the main line, the variations that replace the move just played.
  const branches = !variation && ply > 0 ? variations.map((v, index) => ({ v, index })).filter(({ v }) => v.at === ply - 1) : [];
  const byCountry = (at: number) => ((at % 2 === 0) === (opening.side === 'white') ? opening.country : opponentOf(game, opening.side));
  const current = ply > 0 ? plies[ply - 1] : null;
  const board = current ? current.board : game.start;
  const score = current ? current.eval : game.startEval;
  const chance = Math.round((opening.side === 'white' ? whiteChance(score) : 1 - whiteChance(score)) * 100);
  const opponent = opponentOf(game, opening.side);
  const ownMove = current && ((ply - 1) % 2 === 0) === (opening.side === 'white');

  return (
    <article className="learn-lesson">
      <button className="learn-back" onClick={onBack}>← All {nameOf(opening.country)} openings</button>
      <header className="learn-lesson-head">
        <span className={`learn-tag${opening.resembles ? '' : ' original'}`}>{opening.resembles ? `Like the ${opening.resembles}` : `Only ${nameOf(opening.country)} can play it`}</span>
        <h3>{opening.name}</h3>
        <p>{opening.idea}</p>
      </header>
      <div className="learn-opponents" role="group" aria-label="Opponent">
        <span>{nameOf(opening.country)} as {opening.side} against</span>
        {opening.games.map(key => {
          const g = data.games[key];
          return <button key={key} className={key === gameKey ? 'is-active' : ''} onClick={() => setGameKey(key)}>{nameOf(opponentOf(g, opening.side))}</button>;
        })}
      </div>
      <div className="learn-study">
        <div className="learn-board-wrap">
          <Board board={board} white={game.white} black={game.black} flipped={opening.side === 'black'}
            from={current?.uci.slice(0, 2)} to={current?.uci.slice(2, 4)} blast={current?.blast} />
          <div className="learn-controls">
            <button onClick={() => setPly(0)} disabled={ply === 0} aria-label="Start">⏮</button>
            <button onClick={() => setPly(p => Math.max(0, p - 1))} disabled={ply === 0} aria-label="Previous move">◀</button>
            <button onClick={() => setPly(p => Math.min(plies.length, p + 1))} disabled={ply === plies.length} aria-label="Next move">▶</button>
            <button onClick={() => setPly(plies.length)} disabled={ply === plies.length} aria-label="End">⏭</button>
          </div>
        </div>
        <div className="learn-side">
          <div className="learn-chance">
            <div><span>{nameOf(opening.country)}'s winning chances</span><strong>{chance}%</strong></div>
            <div className="learn-chance-bar"><i style={{ width: `${chance}%` }} /></div>
            <small>From Game Review's evaluation against {nameOf(opponent)}{ply === 0 ? ', before the first move' : ''}.</small>
          </div>
          <div className={`learn-note${ownMove ? ' own' : ''}`} aria-live="polite">
            {current ? <>
              <strong>{moveLabel(ply - 1, current.san)}{current.blast ? ' 💥' : ''}</strong>
              <p>{current.note}</p>
              {branches.length > 0 && (
                <div className="learn-branches">
                  <span>{byCountry(ply - 1) === opening.country ? 'Also playable here:' : `If ${nameOf(byCountry(ply - 1))} plays instead:`}</span>
                  {branches.map(({ v, index }) => (
                    <button key={index} onClick={() => showVariation(index)}>{moveLabel(v.at, v.plies[0].san)}</button>
                  ))}
                </div>
              )}
              {branches.length === 0 && current.alts.length > 0 && !variation && <small>The book also plays {current.alts.join(' or ')} here.</small>}
            </> : <>
              <strong>Starting position</strong>
              <p>{nameOf(game.white)} (White) against {nameOf(game.black)} (Black). Step through the book's main line with ▶ or the arrow keys.</p>
            </>}
          </div>
          {variation && (
            <div className="learn-variation-bar">
              <span>Variation: {moveLabel(variation.at, variation.plies[0].san)} instead of {moveLabel(variation.at, game.plies[variation.at].san)}</span>
              <button onClick={backToMain}>Back to the main line</button>
            </div>
          )}
          <ol className="learn-moves">
            {plies.map((p, index) => (
              <li key={index} className={variation && index >= variation.at ? 'is-variation' : ''}>
                <button className={index + 1 === ply ? 'is-active' : ''} onClick={() => setPly(index + 1)}>{moveLabel(index, p.san)}</button>
              </li>
            ))}
          </ol>
          {!variation && variations.length > 0 && (
            <div className="learn-variation-list">
              <span>Variations</span>
              {variations.map((v, index) => (
                <button key={index} onClick={() => showVariation(index)}>
                  {moveLabel(v.at, v.plies[0].san)} <small>instead of {game.plies[v.at].san}</small>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
    </article>
  );
}

export default function OpeningSchool({ onClose }: { onClose: () => void }) {
  useEscapeToClose(onClose);
  const [data, setData] = useState<Data | null>(null);
  const [failed, setFailed] = useState(false);
  const [country, setCountry] = useState('USA');
  const [openingId, setOpeningId] = useState<string | null>(null);
  useEffect(() => {
    import('../data/openings.json').then(module => setData(module.default as unknown as Data)).catch(() => setFailed(true));
  }, []);

  const byCountry = useMemo(() => {
    const out: Record<string, Opening[]> = {};
    data?.openings.forEach(o => (out[o.country] ??= []).push(o));
    return out;
  }, [data]);
  const countries = Object.keys(COUNTRY_DESCRIPTIONS).filter(c => byCountry[c]?.length || !data);
  const opening = data?.openings.find(o => o.id === openingId) ?? null;
  const list = byCountry[country] ?? [];

  return (
    <div className="learn-overlay" role="dialog" aria-modal="true" aria-label="Learn openings" onClick={event => event.target === event.currentTarget && onClose()}>
      <section className="learn-shell">
        <button className="learn-close" onClick={onClose} aria-label="Close Learn">×</button>
        <aside className="learn-index">
          <h2>Learn openings</h2>
          <p>The first moves each country's engine likes best, from a deep search of every matchup.</p>
          <nav aria-label="Countries">
            {countries.map(c => (
              <button key={c} className={c === country ? 'is-active' : ''} onClick={() => { setCountry(c); setOpeningId(null); }}>
                <span>{nameOf(c)}</span><small>{byCountry[c]?.length ?? ''}</small>
              </button>
            ))}
          </nav>
        </aside>
        <div className="learn-main">
          {failed && <p className="learn-empty">The openings could not be loaded. Check your connection and reopen Learn.</p>}
          {!data && !failed && <p className="learn-empty" role="status">Loading openings…</p>}
          {data && opening && <OpeningLesson opening={opening} data={data} onBack={() => setOpeningId(null)} />}
          {data && !opening && <>
            <header className="learn-country-head">
              <h3>{nameOf(country)}</h3>
              <ul>{COUNTRY_DESCRIPTIONS[country]?.rules.map(rule => <li key={rule}>{rule}</li>)}</ul>
            </header>
            {(['white', 'black'] as const).map(side => {
              const items = list.filter(o => o.side === side);
              return items.length > 0 && (
                <section key={side} className="learn-group">
                  <h4>As {side === 'white' ? 'White' : 'Black'}</h4>
                  <div className="learn-cards">{items.map(o => <OpeningCard key={o.id} opening={o} data={data} onOpen={() => setOpeningId(o.id)} />)}</div>
                </section>
              );
            })}
          </>}
        </div>
      </section>
    </div>
  );
}
