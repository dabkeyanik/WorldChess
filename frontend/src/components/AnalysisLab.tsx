import React, { useEffect, useMemo, useState } from 'react';
import { GamePiece, GameSession } from '../types/game';
import { gameAPI } from '../utils/api';
import './AnalysisLab.css';

type Tool = 'erase' | `${'white'|'black'}-${GamePiece['type']}`;
type Result = { score_pawns:number; depth:number; engine:string; best_move:{from:string;to:string}|null; principal_variation:{from:string;to:string}[] };

const types: GamePiece['type'][] = ['king','queen','rook','bishop','knight','pawn'];
const initialPieces = (): GamePiece[] => {
  const out: GamePiece[] = [];
  const back: GamePiece['type'][] = ['rook','knight','bishop','queen','king','bishop','knight','rook'];
  for (let file=0; file<8; file++) {
    out.push({type:back[file],color:'white',position:`${'abcdefgh'[file]}1`,has_moved:false});
    out.push({type:'pawn',color:'white',position:`${'abcdefgh'[file]}2`,has_moved:false});
    out.push({type:'pawn',color:'black',position:`${'abcdefgh'[file]}7`,has_moved:false});
    out.push({type:back[file],color:'black',position:`${'abcdefgh'[file]}8`,has_moved:false});
  }
  return out;
};

export default function AnalysisLab({session,onClose}:{session:GameSession|null;onClose:()=>void}) {
  const source = session?.game_state;
  const [pieces,setPieces] = useState<GamePiece[]>(source?.pieces ?? initialPieces());
  const [whiteCountry,setWhiteCountry] = useState(source?.white_country ?? 'USA');
  const [blackCountry,setBlackCountry] = useState(source?.black_country ?? 'FRANCE');
  const [side,setSide] = useState<'white'|'black'>(source?.current_player ?? 'white');
  const [countries,setCountries] = useState<string[]>([]);
  const [tool,setTool] = useState<Tool>('white-pawn');
  const [result,setResult] = useState<Result|null>(null);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  const history = source?.move_history ?? [];
  const [ply,setPly] = useState(Math.max(0, history.length - 1));
  const [custom,setCustom] = useState(!session);
  useEffect(()=>{ gameAPI.getCountries().then(setCountries).catch(()=>setError('Could not load countries.')); },[]);
  const map = useMemo(()=>new Map(pieces.map(p=>[p.position,p])),[pieces]);
  const place=(position:string)=>{setCustom(true);setPieces(current=>{
    const rest=current.filter(p=>p.position!==position);
    if(tool==='erase') return rest;
    const [color,type]=tool.split('-') as [GamePiece['color'],GamePiece['type']];
    return [...rest,{color,type,position,has_moved:false}];
  })};
  const analyze=async()=>{
    setBusy(true); setError('');
    try { setResult(session && history.length && !custom ? await gameAPI.analyzeSession(session.session_id, 3, ply) : await gameAPI.analyzeLab({white_country:whiteCountry,black_country:blackCountry,side_to_move:side,pieces,depth:3})); }
    catch(e:any){ setError(e?.response?.data?.detail ?? 'Analysis failed. Check that both royal pieces are present.'); }
    finally { setBusy(false); }
  };
  return <div className="analysis-overlay" onMouseDown={e=>e.target===e.currentTarget&&onClose()}>
    <section className="analysis-lab" role="dialog" aria-modal="true" aria-label="WorldChess analysis lab">
      <header><div><small>WORLDCHESS ENGINE</small><h2>Analysis Lab</h2><p>Build a variant position, then inspect the strongest line.</p></div><button onClick={onClose} aria-label="Close">×</button></header>
      <div className="analysis-workspace">
        <div className="analysis-board" aria-label="Editable chess board">
          {Array.from({length:64},(_,i)=>{const rank=7-Math.floor(i/8),file=i%8,pos=`${'abcdefgh'[file]}${rank+1}`,p=map.get(pos);return <button key={pos} className={`analysis-square ${(file+rank)%2?'dark':'light'}`} onClick={()=>place(pos)} aria-label={`${pos}${p?` ${p.color} ${p.type}`:''}`}>
            {p&&<img src={`/assets/pieces/generated/${p.color}-${p.type}.png`} alt=""/>}<span>{file===0&&rank+1}{rank===0&&'abcdefgh'[file]}</span>
          </button>})}
        </div>
        <aside>
          {history.length>0&&<div className="analysis-review"><label>Game review · ply {ply}<input type="range" min="0" max={history.length-1} value={ply} onChange={e=>{const n=Number(e.target.value);setPly(n);setPieces(history[n].pieces);setSide(n%2===0?'white':'black');setCustom(false);setResult(null)}}/></label><span>{custom?'Custom position':history[ply]?.notation??'Starting position'}</span></div>}
          <div className="analysis-controls"><label>White country<select value={whiteCountry} onChange={e=>{setWhiteCountry(e.target.value);setCustom(true)}}>{countries.map(c=><option key={c}>{c}</option>)}</select></label><label>Black country<select value={blackCountry} onChange={e=>{setBlackCountry(e.target.value);setCustom(true)}}>{countries.map(c=><option key={c}>{c}</option>)}</select></label><label>To move<select value={side} onChange={e=>{setSide(e.target.value as 'white'|'black');setCustom(true)}}><option value="white">White</option><option value="black">Black</option></select></label></div>
          <div className="analysis-palette"><button className={tool==='erase'?'active':''} onClick={()=>setTool('erase')}>Erase</button>{(['white','black'] as const).flatMap(color=>types.map(type=><button key={`${color}-${type}`} className={tool===`${color}-${type}`?'active':''} onClick={()=>setTool(`${color}-${type}`)}><img src={`/assets/pieces/generated/${color}-${type}.png`} alt={`${color} ${type}`}/></button>))}</div>
          <div className="analysis-actions"><button onClick={()=>{setPieces([]);setCustom(true)}}>Clear</button><button onClick={()=>{setPieces(source?.pieces??initialPieces());setCustom(!session)}}>Reset</button><button className="analyze-btn" disabled={busy} onClick={analyze}>{busy?'Calculating…':'Analyze position'}</button></div>
          {error&&<p className="analysis-error">{error}</p>}
          {result&&<div className="analysis-result"><small>{result.engine} · depth {result.depth}</small><strong>{result.score_pawns>0?'+':''}{result.score_pawns}</strong><span>{result.score_pawns>0?'White is better':result.score_pawns<0?'Black is better':'Balanced'}</span><h3>Best move</h3><b>{result.best_move?`${result.best_move.from} → ${result.best_move.to}`:'No legal move'}</b><h3>Principal variation</h3><p>{result.principal_variation.map(m=>`${m.from}${m.to}`).join('  ')||'—'}</p></div>}
        </aside>
      </div>
    </section>
  </div>;
}
