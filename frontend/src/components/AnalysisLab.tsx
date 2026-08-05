import React, { useEffect, useMemo, useRef, useState } from 'react';
import { GamePiece, GameSession } from '../types/game';
import { gameAPI } from '../utils/api';
import { COUNTRY_DESCRIPTIONS } from '../utils/countryDescriptions';
import './AnalysisLab.css';

type Tool = 'erase' | `${'white'|'black'}-${GamePiece['type']}`;
type Move = {from:string;to:string;promotion?:string|null};
type EngineLine = {score_pawns:number;move:Move;principal_variation?:Move[]};
type Result = {score_pawns:number;depth:number;engine:string;best_move:Move|null;principal_variation:Move[];top_lines?:EngineLine[]};
const types: GamePiece['type'][] = ['king','queen','rook','bishop','knight','pawn'];

const initialPieces = (): GamePiece[] => {
  const out: GamePiece[] = [], back: GamePiece['type'][] = ['rook','knight','bishop','queen','king','bishop','knight','rook'];
  for (let f=0;f<8;f++) {
    out.push({type:back[f],color:'white',position:`${'abcdefgh'[f]}1`,has_moved:false},{type:'pawn',color:'white',position:`${'abcdefgh'[f]}2`,has_moved:false},{type:'pawn',color:'black',position:`${'abcdefgh'[f]}7`,has_moved:false},{type:back[f],color:'black',position:`${'abcdefgh'[f]}8`,has_moved:false});
  }
  return out;
};

const pieceAsset=(piece:Pick<GamePiece,'color'|'type'|'position'>,whiteCountry:string,blackCountry:string)=>{
  const country=piece.color==='white'?whiteCountry:blackCountry;
  const special:Record<string,string|undefined>={
    USA:piece.type==='rook'?'tank-rook':undefined,FRANCE:piece.type==='king'?'napoleon-king':undefined,
    RUSSIA:piece.type==='queen'?'russia-king':undefined,VATICAN_CITY:piece.type==='king'?'pope-king':undefined,
    UK:piece.type==='king'?'uk-king':undefined,GERMANY:piece.type==='knight'?'explosive-knight':undefined,
    SAUDI_ARABIA:piece.type==='bishop'?'desert-bishop':undefined,JAPAN:piece.type==='bishop'?'sakura-bishop':undefined,
    JEFF:piece.type==='queen'?'nuclear-queen':undefined,AUSTRALIA:piece.type==='bishop'?'poison-bishop':undefined,
    INDIA:piece.type==='knight'?'shield-knight':undefined,NDONGO:piece.type==='queen'?'ndongo-queen':undefined,
    MEXICO:piece.type==='pawn'&&piece.position.endsWith(piece.color==='white'?'4':'5')?'wall-pawn':undefined,
  };
  return `/assets/pieces/generated/${piece.color}-${special[country]??piece.type}.png`;
};

const point=(square:string,flipped:boolean)=>{const f=square.charCodeAt(0)-97,r=Number(square[1])-1;return flipped?{x:7-f+.5,y:r+.5}:{x:f+.5,y:7-r+.5}};

export default function AnalysisLab({session,onClose}:{session:GameSession|null;onClose:()=>void}) {
  const source=session?.game_state;
  const [pieces,setPieces]=useState<GamePiece[]>(source?.pieces??initialPieces());
  const [whiteCountry,setWhiteCountry]=useState(source?.white_country??'USA');
  const [blackCountry,setBlackCountry]=useState(source?.black_country??'FRANCE');
  const [side,setSide]=useState<'white'|'black'>(source?.current_player??'white');
  const [countries,setCountries]=useState<string[]>([]),[tool,setTool]=useState<Tool>('white-pawn');
  const [result,setResult]=useState<Result|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const [depth,setDepth]=useState(3),[flipped,setFlipped]=useState(false),[custom,setCustom]=useState(!session);
  const history=source?.move_history??[]; const [ply,setPly]=useState(Math.max(0,history.length-1));
  const requestId=useRef(0); const map=useMemo(()=>new Map(pieces.map(p=>[p.position,p])),[pieces]);
  useEffect(()=>{gameAPI.getCountries().then(setCountries).catch(()=>setError('Country data is unavailable.'));},[]);

  const updateSquare=(position:string,moveFrom?:string)=>{setCustom(true);setPieces(current=>{
    if(moveFrom){const moving=current.find(p=>p.position===moveFrom);if(!moving)return current;return [...current.filter(p=>p.position!==moveFrom&&p.position!==position),{...moving,position,has_moved:true}];}
    const rest=current.filter(p=>p.position!==position);if(tool==='erase')return rest;
    const [color,type]=tool.split('-') as [GamePiece['color'],GamePiece['type']];return [...rest,{color,type,position,has_moved:false}];
  });};

  useEffect(()=>{
    if(!pieces.length){setResult(null);setBusy(false);return;}
    const id=++requestId.current;setBusy(true);setError('');
    const timer=window.setTimeout(async()=>{try{
      const data=session&&history.length&&!custom?await gameAPI.analyzeSession(session.session_id,depth,ply):await gameAPI.analyzeLab({white_country:whiteCountry,black_country:blackCountry,side_to_move:side,pieces,depth});
      if(id===requestId.current)setResult(data);
    }catch(e:any){if(id===requestId.current){setResult(null);setError(e?.response?.data?.detail??'Add both royal pieces to analyze this position.');}}
    finally{if(id===requestId.current)setBusy(false);}},650);
    return()=>window.clearTimeout(timer);
  },[pieces,whiteCountry,blackCountry,side,depth,ply,custom,session]);

  const ordered=Array.from({length:64},(_,i)=>{const row=Math.floor(i/8),col=i%8,file=flipped?7-col:col,rank=flipped?row:7-row;return {file,rank,pos:`${'abcdefgh'[file]}${rank+1}`};});
  const lines=result?.top_lines?.length?result.top_lines:(result?.best_move?[{score_pawns:result.score_pawns,move:result.best_move,principal_variation:result.principal_variation}]:[]);
  const evalPercent=Math.max(4,Math.min(96,50+(result?.score_pawns??0)*7));
  return <div className="analysis-overlay">
    <main className="analysis-lab" aria-label="Position Studio">
      <header><div><small>WORLDCHESS ENGINE</small><h2>Position Studio</h2><p>Build, review, and interrogate any WorldChess position.</p></div><div className="analysis-engine-state"><span className={busy?'thinking':''}/><b>{busy?'Engine thinking':'Live analysis'}</b><small>Depth {result?.depth??depth}</small></div><button onClick={onClose} aria-label="Return to arena">Return to arena →</button></header>
      <div className="analysis-workspace">
        <section className="analysis-board-stage">
          <div className="analysis-eval" title={`${result?.score_pawns??0} pawns`}><span style={{height:`${evalPercent}%`}}/><b>{result?`${result.score_pawns>0?'+':''}${result.score_pawns}`:'—'}</b></div>
          <div className="analysis-board" aria-label="Editable WorldChess board">
            {ordered.map(({file,rank,pos})=>{const p=map.get(pos);return <button key={pos} className={`analysis-square ${(file+rank)%2?'dark':'light'}`} onClick={()=>updateSquare(pos)} onDragOver={e=>e.preventDefault()} onDrop={e=>{e.preventDefault();updateSquare(pos,e.dataTransfer.getData('worldchess/source')||undefined)}} aria-label={`${pos}${p?` ${p.color} ${p.type}`:''}`}>
              {p&&<img draggable src={pieceAsset(p,whiteCountry,blackCountry)} onDragStart={e=>{e.dataTransfer.setData('worldchess/source',pos);e.dataTransfer.effectAllowed='move'}} alt={`${p.color} ${p.type}`}/>}<span>{file===0&&rank+1}{rank===0&&'abcdefgh'[file]}</span>
            </button>})}
            <svg className="analysis-arrows" viewBox="0 0 8 8" aria-hidden="true"><defs><marker id="analysis-arrow" markerWidth="4" markerHeight="4" refX="3" refY="2" orient="auto"><path d="M0,0 L4,2 L0,4 z"/></marker></defs>{lines.slice(0,3).map((line,i)=>{const a=point(line.move.from,flipped),b=point(line.move.to,flipped);return <line key={`${line.move.from}${line.move.to}`} x1={a.x} y1={a.y} x2={b.x} y2={b.y} className={`line-${i+1}`} markerEnd="url(#analysis-arrow)"/>})}</svg>
          </div>
          <div className="analysis-board-tools"><button onClick={()=>setFlipped(v=>!v)}>Flip board</button><button onClick={()=>{setPieces([]);setCustom(true)}}>Clear</button><button onClick={()=>{setPieces(source?.pieces??initialPieces());setCustom(!session)}}>Reset position</button></div>
          {history.length>0&&<div className="analysis-review"><label><span>GAME REVIEW</span><b>{custom?'Custom position':history[ply]?.notation??'Starting position'}</b><input type="range" min="0" max={history.length-1} value={ply} onChange={e=>{const n=Number(e.target.value);setPly(n);setPieces(history[n].pieces);setSide(n%2===0?'white':'black');setCustom(false)}}/></label></div>}
        </section>
        <aside className="analysis-console">
          <div className="analysis-position-config"><label>White nation<select value={whiteCountry} onChange={e=>{setWhiteCountry(e.target.value);setCustom(true)}}>{countries.map(c=><option key={c} value={c}>{COUNTRY_DESCRIPTIONS[c]?.name??c}</option>)}</select></label><label>Black nation<select value={blackCountry} onChange={e=>{setBlackCountry(e.target.value);setCustom(true)}}>{countries.map(c=><option key={c} value={c}>{COUNTRY_DESCRIPTIONS[c]?.name??c}</option>)}</select></label><label>Turn<select value={side} onChange={e=>{setSide(e.target.value as 'white'|'black');setCustom(true)}}><option value="white">White to move</option><option value="black">Black to move</option></select></label><label>Search<select value={depth} onChange={e=>setDepth(Number(e.target.value))}><option value="2">Quick</option><option value="3">Balanced</option><option value="4">Deep</option></select></label></div>
          <section className="analysis-lines"><header><span>ENGINE LINES</span><small>{busy?'Refreshing…':'Updates automatically'}</small></header>{error?<p className="analysis-error">{error}</p>:lines.length?lines.slice(0,3).map((line,i)=><div className="analysis-line" key={i}><em>{i+1}</em><strong>{line.score_pawns>0?'+':''}{line.score_pawns}</strong><p>{(line.principal_variation?.length?line.principal_variation:[line.move]).map(m=>`${m.from}${m.to}${m.promotion?.[0]??''}`).join('  ')}</p></div>):<p className="analysis-empty">The engine will begin when the position is valid.</p>}</section>
          <section className="analysis-piece-bank"><header><span>PIECE BANK</span><small>Click or drag onto the board</small></header><button className={tool==='erase'?'active erase':''} onClick={()=>setTool('erase')}>Erase</button>{(['white','black'] as const).map(color=><div className="piece-bank-row" key={color}>{types.map(type=>{const key=`${color}-${type}` as Tool,p={color,type,position:color==='white'?'a1':'a8'} as GamePiece;return <button draggable key={key} className={tool===key?'active':''} onClick={()=>setTool(key)} onDragStart={e=>{setTool(key);e.dataTransfer.effectAllowed='copy'}} title={`${color} ${type}`}><img src={pieceAsset(p,whiteCountry,blackCountry)} alt=""/></button>})}</div>)}</section>
          <section className="analysis-summary"><small>EVALUATION</small><strong>{result?`${result.score_pawns>0?'+':''}${result.score_pawns}`:'—'}</strong><span>{!result?'Waiting for a valid position':result.score_pawns>.35?'White has the initiative':result.score_pawns<-.35?'Black has the initiative':'Position is balanced'}</span></section>
        </aside>
      </div>
    </main>
  </div>;
}
