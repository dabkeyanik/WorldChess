import React, { useEffect, useMemo, useRef, useState } from 'react';
import { GamePiece, GameSession } from '../models/game';
import { gameAPI } from '../services/api';
import { COUNTRY_DESCRIPTIONS } from '../models/countryDescriptions';
import { BLACK_PAWN } from '../models/chess';
import './AnalysisLab.css';

type Tool = 'erase' | `${'white'|'black'}-${GamePiece['type']}`;
type Move = {from:string;to:string;promotion?:string|null;notation?:string};
type EngineLine = {score_pawns:number;move:Move;principal_variation?:Move[]};
type Result = {score_pawns:number;depth:number;requested_depth?:number;completed_depth?:number;selective_depth?:number;nodes?:number;qnodes?:number;nodes_per_second?:number;elapsed_ms?:number;transposition_hits?:number;transposition_cutoffs?:number;cache_hit?:boolean;preliminary?:boolean;fallback_used?:boolean;side_to_move?:'white'|'black';engine:string;best_move:Move|null;principal_variation:Move[];top_lines?:EngineLine[];engine_state?:Record<string,unknown>;move_quality?:{classification:Classification;regret:number;expected_before:number;expected_after:number;confidence?:'preliminary'|'medium'|'high';completed_depth?:number}};
type Classification='pending'|'best'|'excellent'|'good'|'inaccuracy'|'mistake'|'blunder';
type StudioTab='review'|'studio';
type ReviewStatus='idle'|'loading'|'preliminary'|'verifying'|'complete'|'cancelled'|'error';
type CachedPositionAnalysis={positionKey:string;result:Result;completedDepth:number;preliminary:boolean;timestamp:number};
const ANALYSIS_THRESHOLDS={excellent:.15,good:.4,inaccuracy:.9,mistake:1.8};
const classificationLabel:Record<Classification,string>={pending:'… Unverified',best:'★ Best',excellent:'‼ Excellent',good:'✓ Good',inaccuracy:'?! Inaccuracy',mistake:'? Mistake',blunder:'?? Blunder'};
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
const pieceBadge=(piece:GamePiece,whiteCountry:string,blackCountry:string)=>{
  const country=piece.color==='white'?whiteCountry:blackCountry;
  const badge:Record<string,string|undefined>={USA:piece.type==='rook'?'fortified':undefined,GERMANY:piece.type==='knight'?'blast':undefined,JEFF:piece.type==='queen'?'blast':undefined,AUSTRALIA:piece.type==='bishop'?'poison':undefined,INDIA:piece.type==='knight'?'fortified':undefined,COLOMBIA:piece.type==='queen'?'cartel':undefined,NDONGO:piece.type==='queen'?'royal':undefined};
  return badge[country]?`/assets/power-badges/${badge[country]}.png`:null;
};

const point=(square:string,flipped:boolean)=>{const f=square.charCodeAt(0)-97,r=Number(square[1])-1;return flipped?{x:7-f+.5,y:r+.5}:{x:f+.5,y:7-r+.5}};
const positionIdentity=(pieces:GamePiece[],side:'white'|'black',whiteCountry:string,blackCountry:string)=>`${whiteCountry}|${blackCountry}|${side}|${JSON.stringify([...pieces].sort((a,b)=>a.position.localeCompare(b.position)))}`;

export default function AnalysisLab({session,onClose}:{session:GameSession|null;onClose:()=>void}) {
  const source=session?.game_state;
  const [pieces,setPieces]=useState<GamePiece[]>(source?.pieces??initialPieces());
  const [whiteCountry,setWhiteCountry]=useState(source?.white_country??'USA');
  const [blackCountry,setBlackCountry]=useState(source?.black_country??'FRANCE');
  const [side,setSide]=useState<'white'|'black'>(source?.current_player??'white');
  const [countries,setCountries]=useState<string[]>([]),[tool,setTool]=useState<Tool>('white-pawn');
  const [result,setResult]=useState<Result|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const [depth,setDepth]=useState(3),[flipped,setFlipped]=useState(false),[custom,setCustom]=useState(!session);
  const [studioTab,setStudioTab]=useState<StudioTab>(session?.game_state?.move_history?.length?'review':'studio'),[playing,setPlaying]=useState(false);
  const [selectedLine,setSelectedLine]=useState(0);
  const setupMode=studioTab==='studio';
  const [playMode,setPlayMode]=useState(false),[selectedSquare,setSelectedSquare]=useState<string|null>(null);
  const [legalMoves,setLegalMoves]=useState<string[]>([]);
  const [engineState,setEngineState]=useState<Record<string,unknown>|null>(null);
  const [variation,setVariation]=useState<{notation:string;pieces:GamePiece[];side:'white'|'black';engineState:Record<string,unknown>}[]>([]);
  const [branchBasePly,setBranchBasePly]=useState<number|null>(null);
  const [branchRootState,setBranchRootState]=useState<Record<string,unknown>|null>(null);
  const [undoStack,setUndoStack]=useState<GamePiece[][]>([]);
  const reviewCacheKey=session?`worldchess_review_${session.session_id}_v8`:'';
  const [reviewEvals,setReviewEvals]=useState<Record<number,Result>>(()=>{if(!reviewCacheKey)return{};try{return JSON.parse(sessionStorage.getItem(reviewCacheKey)??'{}')}catch{return{}}});
  const [reviewProgress,setReviewProgress]=useState(()=>Object.keys(reviewEvals).length);
  const [prefetchReady,setPrefetchReady]=useState(0);
  const [reviewStatus,setReviewStatus]=useState<ReviewStatus>(Object.keys(reviewEvals).length?'preliminary':'idle');
  const [analysisRefresh,setAnalysisRefresh]=useState(0);
  const history=source?.move_history??[]; const [ply,setPly]=useState(Math.max(0,history.length-1));
  const requestId=useRef(0),analysisKey=useRef(`studio-${Math.random().toString(36).slice(2)}`),analysisCache=useRef(new Map<string,CachedPositionAnalysis>()),prefetchPending=useRef(new Set<string>()); const map=useMemo(()=>new Map(pieces.map(p=>[p.position,p])),[pieces]);
  const activePositionKey=useMemo(()=>positionIdentity(pieces,side,whiteCountry,blackCountry),[pieces,side,whiteCountry,blackCountry]);
  const analyzeRecordedPly=(analysisDepth:number,index:number,signal?:AbortSignal)=>session?.archive_game_id
    ?gameAPI.analyzeArchivedGame(session.archive_game_id,analysisDepth,index,signal)
    :gameAPI.analyzeSession(session!.session_id,analysisDepth,index,signal);
  useEffect(()=>{gameAPI.getCountries().then(setCountries).catch(()=>setError('Country data is unavailable.'));},[]);
  useEffect(()=>{if(session)return;gameAPI.getAnalysisSetup(whiteCountry,blackCountry).then(data=>setPieces(data.pieces)).catch(()=>setError('Could not load the opening formation.'));},[]);

  const beginReviewBranch=()=>{const state=engineState??result?.engine_state??null;if(studioTab==='review'&&branchBasePly===null){setBranchBasePly(ply);setBranchRootState(state);setEngineState(state);setPlayMode(true);setPlaying(false);setVariation([]);setCustom(true)}return state};
  const playMove=async(from:string,to:string)=>{setError('');const state=studioTab==='review'?beginReviewBranch():engineState;try{const data=await gameAPI.playAnalysisMove({white_country:whiteCountry,black_country:blackCountry,side_to_move:side,pieces,engine_state:state,from_square:from,to_square:to});setPieces(data.game_state.pieces);setSide(data.game_state.current_player);setEngineState(data.engine_state);setCustom(true);const last=data.game_state.move_history?.[data.game_state.move_history.length-1];setVariation(v=>[...v,{notation:last?.notation??`${from}${to}`,pieces:data.game_state.pieces,side:data.game_state.current_player,engineState:data.engine_state}]);setSelectedSquare(null);setLegalMoves([])}catch(e:any){setError(e?.response?.data?.detail??'That move is not legal.');setSelectedSquare(null);setLegalMoves([])}};
  const selectPlayPiece=async(position:string)=>{const piece=map.get(position);if(!piece||piece.color!==side){setSelectedSquare(null);setLegalMoves([]);return}const state=studioTab==='review'?beginReviewBranch():engineState;setSelectedSquare(position);try{setLegalMoves(await gameAPI.getAnalysisLegalMoves({white_country:whiteCountry,black_country:blackCountry,side_to_move:side,pieces,engine_state:state,from_square:position}))}catch{setLegalMoves([])}};
  const playLine=async(line:Move[],through:number)=>{let localPieces=pieces,localSide=side,localState=engineState??result?.engine_state??null;const additions:{notation:string;pieces:GamePiece[];side:'white'|'black';engineState:Record<string,unknown>}[]=[];try{if(studioTab==='review'&&branchBasePly===null){setBranchBasePly(ply);setBranchRootState(localState);setVariation([])}for(let i=0;i<=through;i++){const move=line[i],data=await gameAPI.playAnalysisMove({white_country:whiteCountry,black_country:blackCountry,side_to_move:localSide,pieces:localPieces,engine_state:localState,from_square:move.from,to_square:move.to,promotion:move.promotion});localPieces=data.game_state.pieces;localSide=data.game_state.current_player;localState=data.engine_state;const last=data.game_state.move_history?.[data.game_state.move_history.length-1];additions.push({notation:last?.notation??`${move.from}${move.to}`,pieces:localPieces,side:localSide,engineState:localState})}setPlayMode(true);setPlaying(false);setPieces(localPieces);setSide(localSide);setEngineState(localState);setVariation(v=>[...v,...additions]);setCustom(true)}catch(e:any){setError(e?.response?.data?.detail??'The engine line could not be played from this branch.')}};
  const reviewBranch=studioTab==='review'&&branchBasePly!==null;
  const updateSquare=(position:string,moveFrom?:string)=>{const boardPlay=playMode||studioTab==='review';if(!setupMode&&studioTab!=='review')return;if(boardPlay){if(moveFrom){void playMove(moveFrom,position);return}if(!selectedSquare){void selectPlayPiece(position);return}if(position===selectedSquare){setSelectedSquare(null);setLegalMoves([]);return}if(map.get(position)?.color===side){void selectPlayPiece(position);return}void playMove(selectedSquare,position);return}setEngineState(null);setCustom(true);setPieces(current=>{
    setUndoStack(stack=>[...stack.slice(-19),current]);
    if(moveFrom){const moving=current.find(p=>p.position===moveFrom);if(!moving)return current;return [...current.filter(p=>p.position!==moveFrom&&p.position!==position),{...moving,position,has_moved:true}];}
    const rest=current.filter(p=>p.position!==position);if(tool==='erase')return rest;
    const [color,type]=tool.split('-') as [GamePiece['color'],GamePiece['type']];return [...rest,{color,type,position,has_moved:false}];
  });};

  const changeCountry=async(color:'white'|'black',country:string)=>{
    const nextWhite=color==='white'?country:whiteCountry,nextBlack=color==='black'?country:blackCountry;
    color==='white'?setWhiteCountry(country):setBlackCountry(country);setCustom(true);setError('');
    try{const setup=await gameAPI.getAnalysisSetup(nextWhite,nextBlack);setUndoStack(s=>[...s.slice(-19),pieces]);setPieces(current=>[...current.filter(p=>p.color!==color),...setup.pieces.filter(p=>p.color===color)]);}
    catch{setError('Could not load that nation’s opening formation.')}
  };
  const resetFormation=async()=>{setError('');try{const setup=await gameAPI.getAnalysisSetup(whiteCountry,blackCountry);setUndoStack(s=>[...s.slice(-19),pieces]);setPieces(setup.pieces);setCustom(true)}catch{setError('Could not reset this matchup.')}};

  const goToPly=(next:number)=>{if(!history.length)return;const started=performance.now(),n=Math.max(0,Math.min(history.length-1,next)),nextSide=history[n].player?history[n].player==='white'?'black':'white':'white',key=positionIdentity(history[n].pieces,nextSide,whiteCountry,blackCountry),candidate=analysisCache.current.get(key)?.result??reviewEvals[n],cached=candidate?.side_to_move===nextSide?candidate:null;requestId.current++;setPly(n);setPieces(history[n].pieces);setSide(nextSide);setResult(cached);setSelectedLine(0);setBusy(!cached);setError('');setCustom(false);setStudioTab('review');setBranchBasePly(null);setBranchRootState(null);setPlayMode(false);setEngineState(cached?.engine_state??null);setVariation([]);setSelectedSquare(null);setLegalMoves([]);if(import.meta.env.DEV)console.debug('analysis_navigation',{board_navigation_ms:performance.now()-started,cache_hit:Boolean(cached),ply:n})};
  useEffect(()=>{if(!history.length||setupMode)return;const key=(e:KeyboardEvent)=>{if(e.key==='ArrowLeft'){e.preventDefault();goToPly(ply-1)}if(e.key==='ArrowRight'){e.preventDefault();goToPly(ply+1)}};window.addEventListener('keydown',key);return()=>window.removeEventListener('keydown',key)},[history.length,ply,setupMode]);
  useEffect(()=>{if(!playing)return;const timer=window.setTimeout(()=>{if(ply>=history.length-1){setPlaying(false);return}goToPly(ply+1)},900);return()=>window.clearTimeout(timer)},[playing,history,ply]);
  useEffect(()=>{
    if(session?.status!=='finished'||history.length<2)return;let cancelled=false;setReviewStatus('loading');
    (async()=>{try{const data=session.archive_game_id?await gameAPI.reviewArchivedGame(session.archive_game_id):await gameAPI.reviewSession(session.session_id);if(cancelled)return;setReviewStatus('verifying');const cache=Object.fromEntries((data.analyses as Result[]).map((analysis,index)=>[index,analysis]));for(const [rawIndex,analysis] of Object.entries(cache)){const index=Number(rawIndex),entry=history[index];if(!entry)continue;const entrySide=entry.player?entry.player==='white'?'black':'white':'white',key=positionIdentity(entry.pieces,entrySide,whiteCountry,blackCountry);analysisCache.current.set(key,{positionKey:key,result:analysis,completedDepth:analysis.completed_depth??analysis.depth,preliminary:Boolean(analysis.preliminary),timestamp:Date.now()})}setReviewEvals(cache);setReviewProgress(Math.min(history.length,data.analyses.length));setPrefetchReady(Math.min(history.length,data.analyses.length));try{sessionStorage.setItem(reviewCacheKey,JSON.stringify(cache))}catch{}setReviewStatus('complete')}catch{if(cancelled)return;setReviewStatus('error')}})();
    return()=>{cancelled=true;setReviewStatus('cancelled')};
  },[session?.session_id,session?.status,history.length,reviewCacheKey,analysisRefresh]);

  useEffect(()=>{
    if(!pieces.length){setResult(null);setBusy(false);return;}
    const id=++requestId.current,positionKey=activePositionKey,controller=new AbortController(),cached=analysisCache.current.get(positionKey);if(cached?.result.side_to_move===side)setResult(cached.result);else setResult(null);setBusy(true);setError('');setSelectedLine(0);
    const timer=window.setTimeout(async()=>{try{
      const request=(requestedDepth:number)=>session&&studioTab==='review'&&!custom
        ?analyzeRecordedPly(requestedDepth,ply,controller.signal)
        :gameAPI.analyzeLab({white_country:whiteCountry,black_country:blackCountry,side_to_move:side,pieces,depth:requestedDepth,engine_state:engineState,analysis_key:analysisKey.current},controller.signal);
      if(!cached){const quick=await request(1);analysisCache.current.set(positionKey,{positionKey,result:quick,completedDepth:quick.completed_depth??quick.depth,preliminary:true,timestamp:Date.now()});if(id===requestId.current&&positionKey===activePositionKey)setResult(quick)}
      if(depth>1&&!controller.signal.aborted){const deep=await request(depth);analysisCache.current.set(positionKey,{positionKey,result:deep,completedDepth:deep.completed_depth??deep.depth,preliminary:Boolean(deep.preliminary),timestamp:Date.now()});if(id===requestId.current&&positionKey===activePositionKey)setResult(deep)}
    }catch(e:any){if(id===requestId.current&&!controller.signal.aborted){setResult(null);setError(e?.response?.data?.detail??'Add both royal pieces to analyze this position.');}}
    finally{if(id===requestId.current)setBusy(false);}},studioTab==='review'?100:350);
    return()=>{window.clearTimeout(timer);controller.abort()};
  },[activePositionKey,depth,ply,custom,session,engineState,analysisRefresh]);

  useEffect(()=>{if(setupMode||custom||!history.length)return;let cancelled=false;
    // Warm every recorded position in the background.  Current and adjacent
    // plies are first, then the workers fan out through the rest of the game.
    // Navigation never waits for this queue and deep analysis may replace a
    // preliminary entry later without changing the board.
    // The visible ply already has its own quick/deep request; prefetch every
    // other position so we do not duplicate that work on initial load.
    const priority=[ply+1,ply-1,ply+2,ply-2,...history.map((_,index)=>index)].filter((index,pos,list)=>index!==ply&&index>=0&&index<history.length&&list.indexOf(index)===pos);
    let cursor=0;
    const ready=new Set<number>();
    const worker=async()=>{while(!cancelled&&cursor<priority.length){const index=priority[cursor++],entry=history[index],entrySide=entry.player?entry.player==='white'?'black':'white':'white',key=positionIdentity(entry.pieces,entrySide,whiteCountry,blackCountry),existing=analysisCache.current.get(key);if((existing?.completedDepth??0)>=1){ready.add(index);setPrefetchReady(ready.size);continue}if(prefetchPending.current.has(key))continue;prefetchPending.current.add(key);try{const prefetched=await analyzeRecordedPly(1,index);if(cancelled)return;analysisCache.current.set(key,{positionKey:key,result:prefetched,completedDepth:prefetched.completed_depth??prefetched.depth,preliminary:true,timestamp:Date.now()});ready.add(index);setPrefetchReady(ready.size);if(index===ply){setResult(current=>current??prefetched);setBusy(false)}}catch{}finally{prefetchPending.current.delete(key)}}};
    void Promise.all([worker(),worker()]);return()=>{cancelled=true}
  },[setupMode,custom,history.length,whiteCountry,blackCountry,analysisRefresh]);

  const ordered=Array.from({length:64},(_,i)=>{const row=Math.floor(i/8),col=i%8,file=flipped?7-col:col,rank=flipped?row:7-row;return {file,rank,pos:`${'abcdefgh'[file]}${rank+1}`};});
  const lines=result?.top_lines?.length?result.top_lines:(result?.best_move?[{score_pawns:result.score_pawns,move:result.best_move,principal_variation:result.principal_variation}]:[]);
  const displayedScore=studioTab==='review'&&!custom?(reviewEvals[ply]?.score_pawns??result?.score_pawns??0):(result?.score_pawns??0);
  const evalPercent=Math.max(4,Math.min(96,50+displayedScore*7));
  const recentSquares=useMemo(()=>{if(custom||ply<=0||!history[ply-1])return new Set<string>();const before=history[ply-1].pieces,after=history[ply].pieces;const beforeAt=new Map(before.map(p=>[p.position,p])),afterAt=new Map(after.map(p=>[p.position,p]));const changed=new Set<string>();for(const [pos,p] of beforeAt){const q=afterAt.get(pos);if(!q||q.type!==p.type||q.color!==p.color)changed.add(pos)}for(const [pos,p] of afterAt){const q=beforeAt.get(pos);if(!q||q.type!==p.type||q.color!==p.color)changed.add(pos)}return changed},[custom,history,ply]);
  const moveAnalysis=(index:number)=>{if(index<=0)return null;const before=reviewEvals[index-1],after=reviewEvals[index];if(!before||!after)return null;if(after.move_quality)return{before,after,loss:after.move_quality.regret,classification:after.move_quality.classification,quality:after.move_quality};const mover=history[index].player;const loss=Math.max(0,mover==='black'?after.score_pawns-before.score_pawns:before.score_pawns-after.score_pawns);let classification:Classification=loss<ANALYSIS_THRESHOLDS.excellent?'excellent':loss<ANALYSIS_THRESHOLDS.good?'good':loss<ANALYSIS_THRESHOLDS.inaccuracy?'inaccuracy':loss<ANALYSIS_THRESHOLDS.mistake?'mistake':'blunder';return{before,after,loss,classification,quality:null}};
  const summary=useMemo(()=>{const weights:Record<Classification,number>={pending:0,best:100,excellent:96,good:84,inaccuracy:62,mistake:32,blunder:0};const out:Record<'white'|'black',Record<Classification,number>&{quality:number;moves:number}>={white:{pending:0,best:0,excellent:0,good:0,inaccuracy:0,mistake:0,blunder:0,quality:0,moves:0},black:{pending:0,best:0,excellent:0,good:0,inaccuracy:0,mistake:0,blunder:0,quality:0,moves:0}};for(let i=1;i<history.length;i++){const a=moveAnalysis(i),color=history[i].player;if(a&&color){out[color][a.classification]++;if(a.classification!=='pending'){out[color].quality+=weights[a.classification];out[color].moves++}}}return out},[reviewEvals,history]);
  const whiteChance=result?Math.round((.5+.5*Math.tanh(result.score_pawns/6))*100):50;
  const visibleReviewProgress=Math.min(history.length,Math.max(reviewProgress,prefetchReady+(result?1:0)));
  const visibleReviewPercent=history.length?Math.round(visibleReviewProgress/history.length*100):0;
  const whiteName=session?.white_username??'White';const blackName=session?.black_username??'Black';
  return <div className="analysis-overlay">
    <main className="analysis-lab" aria-label="Position Studio">
      <div className={`analysis-workspace${studioTab==='review'?' is-review':''}`}>
        {history.length>0&&studioTab==='review'&&<aside className="analysis-ledger-panel"><section className="analysis-move-ledger"><header><span>MOVE LEDGER</span><small>{reviewStatus==='complete'?'Review complete':`${visibleReviewProgress} of ${history.length} · background analysis`}</small></header><div className="review-progress-copy"><b>{visibleReviewPercent}%</b><span>{reviewStatus==='complete'?'Review classifications complete':reviewProgress>0?'Refining move classifications':'Preparing positions while you browse'}</span></div><div className="review-progress"><span style={{width:`${visibleReviewPercent}%`}}/></div><div>{history.map((entry,i)=>{const analysis=moveAnalysis(i);return <button key={i} className={`${i===0?'ledger-start ':''}${ply===i?'active ':''}${analysis?`move-${analysis.classification}`:'move-pending'}`} onClick={()=>goToPly(i)}><em>{i===0?'START':`${Math.ceil(i/2)}${entry.player==='black'?'…':'.'}`}</em><strong>{entry.notation??'Initial position'}</strong><small>{analysis?classificationLabel[analysis.classification]:i===0?'Position':'···'}</small></button>})}</div></section></aside>}
        <section className="analysis-board-stage">
          <div className="analysis-player-bar analysis-player-bar--top"><span className="analysis-avatar">{flipped ? '♙' : BLACK_PAWN}</span><div><strong>{flipped?whiteName:blackName}</strong><small>{COUNTRY_DESCRIPTIONS[flipped?whiteCountry:blackCountry]?.name??(flipped?whiteCountry:blackCountry)}</small></div></div>
          {studioTab==='review'&&<div className={`analysis-board-verdict ${ply>0&&moveAnalysis(ply)?`move-${moveAnalysis(ply)!.classification}`:'move-start'}`}><small>{ply>0?`${history[ply].player?.toUpperCase()} PLAYED`:`${side.toUpperCase()} TO MOVE`}</small><strong>{ply>0?(history[ply].notation??`Move ${ply}`):'Initial position'}</strong><span>{ply>0&&moveAnalysis(ply)?classificationLabel[moveAnalysis(ply)!.classification]:(busy?'Loading analysis':'Ready')}</span></div>}
          <div className="analysis-eval" title={`${displayedScore} pawns`}><span style={{height:`${evalPercent}%`}}/><b>{`${displayedScore>0?'+':''}${displayedScore}`}</b></div>
          <div className="analysis-board" aria-label="Editable WorldChess board">
            {ordered.map(({file,rank,pos})=>{const p=map.get(pos),legal=legalMoves.includes(pos),interactive=setupMode||studioTab==='review';return <button key={pos} className={`analysis-square ${(file+rank)%2?'dark':'light'} ${recentSquares.has(pos)?'last-move':''} ${interactive?'is-editable':''} ${selectedSquare===pos?'analysis-selected':''} ${legal?'analysis-legal':''} ${legal&&p?'analysis-capture':''}`} onClick={()=>updateSquare(pos)} onDragOver={e=>{if(interactive)e.preventDefault()}} onDrop={e=>{e.preventDefault();updateSquare(pos,e.dataTransfer.getData('worldchess/source')||undefined)}} aria-label={`${pos}${p?` ${p.color} ${p.type}`:''}`}>
              {p&&<><img draggable={interactive} src={pieceAsset(p,whiteCountry,blackCountry)} onDragStart={e=>{if(!interactive){e.preventDefault();return}e.dataTransfer.setData('worldchess/source',pos);e.dataTransfer.effectAllowed='move';if(playMode||studioTab==='review')void selectPlayPiece(pos)}} alt={`${p.color} ${p.type}`}/>{pieceBadge(p,whiteCountry,blackCountry)&&<img className="analysis-power-badge" src={pieceBadge(p,whiteCountry,blackCountry)!} alt="Special ability"/>}</>}<span>{file===0&&rank+1}{rank===0&&'abcdefgh'[file]}</span>
            </button>})}
            <svg className="analysis-arrows" viewBox="0 0 8 8" preserveAspectRatio="none" aria-hidden="true"><defs><marker id="analysis-arrow" markerUnits="userSpaceOnUse" markerWidth=".34" markerHeight=".34" refX=".3" refY=".17" orient="auto"><path d="M0,0 L.34,.17 L0,.34 z"/></marker></defs>{result?.side_to_move===side&&lines[selectedLine]&&(()=>{const line=lines[selectedLine],a=point(line.move.from,flipped),b=point(line.move.to,flipped);return <line x1={a.x} y1={a.y} x2={b.x} y2={b.y} className="line-1" markerEnd="url(#analysis-arrow)"/>})()}</svg>
          </div>
          {studioTab==='review'&&<div className="analysis-arrow-key"><i/><span>{lines[selectedLine]&&result?.side_to_move===side?<><b>{(result.completed_depth??result.depth)<2?'CANDIDATE LINE':ply===0?'ENGINE CHOICE':'BEST CONTINUATION'}</b>{side.toUpperCase()} to move · {lines[selectedLine].move.notation??`${lines[selectedLine].move.from}–${lines[selectedLine].move.to}`}</>:<><b>ENGINE LINE</b>Calculating {side.toUpperCase()}’s move…</>}</span></div>}
          <div className="analysis-player-bar analysis-player-bar--bottom"><span className="analysis-avatar">{flipped ? BLACK_PAWN : '♙'}</span><div><strong>{flipped?blackName:whiteName}</strong><small>{COUNTRY_DESCRIPTIONS[flipped?blackCountry:whiteCountry]?.name??(flipped?blackCountry:whiteCountry)}</small></div></div>
          {history.length>0&&!setupMode&&<div className="analysis-navigation"><button onClick={()=>goToPly(0)} aria-label="First move"><b>|‹</b><small>First</small></button><button onClick={()=>goToPly(ply-1)} aria-label="Previous move"><b>‹</b><small>Back</small></button><button className="play" onClick={()=>setPlaying(v=>!v)} aria-label={playing?'Pause':'Play'}><b>{playing?'Ⅱ':'▶'}</b><small>{playing?'Pause':'Play'}</small></button><button onClick={()=>goToPly(ply+1)} aria-label="Next move"><b>›</b><small>Next</small></button><button onClick={()=>goToPly(history.length-1)} aria-label="Final position"><b>›|</b><small>Latest</small></button><span>Move {ply+1} / {history.length}</span></div>}
        </section>
        <aside className="analysis-console">
          <div className="analysis-console-head"><div><small>WORLDCHESS ENGINE</small><strong>{studioTab==='review'?'Game Review':'Position Studio'}</strong></div><div className="analysis-engine-state"><span className={busy?'thinking':''}/><b>{busy?(result?'Refining analysis':'Finding candidate moves'):'Live analysis'}</b><small>{result?`Depth ${result.completed_depth??result.depth}/${depth}${result.selective_depth?` · sel ${result.selective_depth}`:''}`:`Target depth ${depth}`}</small></div><button onClick={onClose}>Close</button></div>
          <nav className="analysis-tabs" aria-label="Studio mode">{(['studio','review'] as StudioTab[]).map(tab=><button key={tab} disabled={tab==='review'&&!history.length} className={studioTab===tab?'active':''} onClick={()=>{setStudioTab(tab);setPlaying(false)}}>{tab==='review'?'Game review':'Position studio'}</button>)}</nav>
          <div className="analysis-context"><small>{studioTab==='review'?'GAME REVIEW':'LIVE POSITION STUDIO'}</small><strong>{studioTab==='review'?'Every move, explained':'Build. Move. Analyze.'}</strong><p>{studioTab==='review'?'Navigate instantly while deeper review continues in the background.':'The engine updates automatically while you arrange or explore the position.'}</p>{studioTab==='review'&&history.length>1&&<button className="analysis-refresh" disabled={reviewProgress<history.length} onClick={()=>{try{sessionStorage.removeItem(reviewCacheKey)}catch{}setReviewEvals({});setReviewProgress(0);setPrefetchReady(0);setResult(null);setError('');setAnalysisRefresh(value=>value+1)}}>{reviewProgress<history.length?'Analyzing in background…':'Refresh analysis'}</button>}{!history.length&&<p className="analysis-review-hint">Game Review unlocks when you open Studio from a finished game.</p>}</div>
          {setupMode&&
          <div className="analysis-position-config"><label>White nation<select value={whiteCountry} onChange={e=>changeCountry('white',e.target.value)}>{countries.map(c=><option key={c} value={c}>{COUNTRY_DESCRIPTIONS[c]?.name??c}</option>)}</select></label><label>Black nation<select value={blackCountry} onChange={e=>changeCountry('black',e.target.value)}>{countries.map(c=><option key={c} value={c}>{COUNTRY_DESCRIPTIONS[c]?.name??c}</option>)}</select></label><label>Turn<select value={side} onChange={e=>{setSide(e.target.value as 'white'|'black');setCustom(true)}}><option value="white">White to move</option><option value="black">Black to move</option></select></label><label>Search<select value={depth} onChange={e=>setDepth(Number(e.target.value))}><option value="2">Quick · depth 2</option><option value="3">Balanced · depth 3</option><option value="4">Deep · depth 4</option><option value="5">Maximum · depth 5</option></select></label></div>
          }
          {setupMode&&<><p className="analysis-formation-note"><strong>{COUNTRY_DESCRIPTIONS[whiteCountry]?.name??whiteCountry}</strong> uses its real variant opening. Some nations deliberately start on unusual ranks or replace standard pieces.</p><button className={`analysis-play-position${playMode?' active':''}`} onClick={()=>{setPlayMode(v=>!v);setSelectedSquare(null)}}>{playMode?'Return to setup':'Play from this position'}</button><section className="analysis-board-actions"><button onClick={()=>setFlipped(v=>!v)}>Flip board</button><button disabled={playMode||!undoStack.length} onClick={()=>{const prior=undoStack[undoStack.length-1];if(prior){setPieces(prior);setUndoStack(s=>s.slice(0,-1))}}}>Undo edit</button><button disabled={playMode} onClick={()=>{setUndoStack(s=>[...s,pieces]);setPieces([]);setCustom(true);setEngineState(null)}}>Clear board</button><button disabled={playMode} onClick={resetFormation}>Reset formation</button></section></>}
          {studioTab==='review'&&reviewBranch&&<section className="analysis-universe active"><header><div><small>ALTERNATE LINE</small><strong>Branch from {branchBasePly===0?'the opening':`move ${branchBasePly}`}</strong></div><button onClick={()=>goToPly(branchBasePly!)}>Return to game</button></header><div className="analysis-branch-track"><button onClick={()=>{if(branchBasePly===null)return;setPieces(history[branchBasePly].pieces);setSide(history[branchBasePly].player?history[branchBasePly].player==='white'?'black':'white':'white');setEngineState(branchRootState);setVariation([]);setCustom(true);setSelectedSquare(null);setLegalMoves([])}}>Recorded position</button>{variation.map((move,i)=><button key={i} onClick={()=>{setPieces(move.pieces);setSide(move.side);setEngineState(move.engineState);setVariation(v=>v.slice(0,i+1));setCustom(true);setSelectedSquare(null);setLegalMoves([])}}>{i+1}. {move.notation}</button>)}</div><p>Keep moving either side. The engine and outcome chances update after every legal move.</p></section>}
          <section className="analysis-lines"><header><span>PRINCIPAL VARIATIONS · MULTIPV {Math.min(5,lines.length)}</span><small>{busy&&result?'Deep analysis is refining these lines…':busy?'Publishing the first completed iteration…':`${result?.preliminary?'Preliminary · ':''}depth ${result?.completed_depth??result?.depth??'—'}/${result?.requested_depth??depth} · ${(result?.nodes_per_second??0).toLocaleString()} n/s${result?.cache_hit?' · cached':''}`}</small></header>{result&&<div className="analysis-search-metrics" aria-label="Engine search statistics"><span><b>{(result.nodes??0).toLocaleString()}</b> nodes</span><span><b>{(result.transposition_hits??0).toLocaleString()}</b> hash hits</span><span><b>{result.elapsed_ms??0}ms</b> elapsed</span><span><b>{result.selective_depth??result.completed_depth??result.depth}</b> selective depth</span></div>}{error?<p className="analysis-error">{error}</p>:lines.length?lines.slice(0,5).map((line,i)=>{const pv=line.principal_variation?.length?line.principal_variation:[line.move];return <div className={`analysis-line ${selectedLine===i?'active':''}`} onClick={()=>setSelectedLine(i)} key={i}><em>{i+1}</em><strong>{line.score_pawns>0?'+':''}{line.score_pawns}</strong><p>{pv.map((m,j)=><button key={`${m.from}${m.to}${j}`} onClick={e=>{e.stopPropagation();void playLine(pv,j)}} title="Play line through this move">{m.notation??`${m.from}${m.to}${m.promotion?.[0]??''}`}</button>)}</p></div>}):<p className="analysis-empty">The engine will begin when the position is valid.</p>}</section>
          {playMode&&!reviewBranch&&<section className="analysis-variation"><header><span>YOUR VARIATION</span><small>{side} to move</small></header><p>{variation.length?variation.map((move,i)=><span key={i}>{i+1}. {move.notation}</span>):'Select a piece, then its destination—or click an engine continuation.'}</p></section>}
          {history.length>1&&!setupMode&&ply>0&&(()=>{const a=moveAnalysis(ply);return a?<section className={`selected-move-analysis move-${a.classification}`}><header><span>{a.quality?.confidence==='preliminary'?'PRELIMINARY · ':''}{classificationLabel[a.classification]}</span><strong>{history[ply].notation}</strong></header><div><p><small>BEST OUTCOME</small>{a.quality?`${Math.round(a.quality.expected_before*100)}%`:`${a.before.score_pawns>0?'+':''}${a.before.score_pawns}`}</p><p><small>AFTER MOVE</small>{a.quality?`${Math.round(a.quality.expected_after*100)}%`:`${a.after.score_pawns>0?'+':''}${a.after.score_pawns}`}</p><p><small>OUTCOME LOST</small>{a.quality?`${(a.loss*100).toFixed(1)}%`:a.loss.toFixed(2)}</p></div><p>{a.classification==='pending'?'The completed search is too shallow to grade this move reliably. It will remain unverified instead of receiving a false Best label.':a.classification==='best'?'This matched the strongest continuation found.':a.classification==='excellent'||a.classification==='good'?'This stayed close to the strongest continuation found.':`The engine preferred ${a.after.best_move?.notation??'another move'} because it preserved more of the mover’s expected result.`}</p>{a.after.best_move&&a.classification!=='pending'&&<small>Try: {a.after.best_move.notation??`${a.after.best_move.from} → ${a.after.best_move.to}`} · click or drag a piece on the board to test it</small>}</section>:null})()}
          {session?.status==='finished'&&!setupMode&&reviewProgress===history.length&&<section className="analysis-game-summary"><header><span>GAME SUMMARY</span><small>Move-quality profile</small></header>{(['white','black'] as const).map(color=><div key={color}><strong>{color==='white'?whiteName:blackName}</strong><span>★ {summary[color].best}</span><span>?! {summary[color].inaccuracy}</span><span>? {summary[color].mistake}</span><span>?? {summary[color].blunder}</span><em>{summary[color].moves?Math.round(summary[color].quality/summary[color].moves):100}/100</em></div>)}</section>}
          {setupMode&&!playMode&&<section className="analysis-piece-bank"><header><span>PIECE BANK</span><small>Setup mode · click or drag</small></header><button className={`erase${tool==='erase'?' active':''}`} onClick={()=>setTool('erase')}>Erase</button>{(['white','black'] as const).map(color=><div className="piece-bank-row" key={color}>{types.map(type=>{const key=`${color}-${type}` as Tool,p={color,type,position:color==='white'?'a1':'a8'} as GamePiece;return <button draggable key={key} className={tool===key?'active':''} onClick={()=>setTool(key)} onDragStart={e=>{setTool(key);e.dataTransfer.effectAllowed='copy'}} title={`${color} ${type}`}><img src={pieceAsset(p,whiteCountry,blackCountry)} alt=""/></button>})}</div>)}</section>}
          <section className="analysis-summary"><small>VARIANT EVALUATION</small><strong>{result?`${result.score_pawns>0?'+':''}${result.score_pawns}`:'—'}</strong><span>{!result?'Waiting for a valid position':result.score_pawns>.35?'White has the initiative':result.score_pawns<-.35?'Black has the initiative':'Position is balanced'}</span>{result&&<div className="analysis-chances"><span style={{width:`${whiteChance}%`}}/><p><b>White {whiteChance}%</b><b>Black {100-whiteChance}%</b></p></div>}</section>
        </aside>
      </div>
    </main>
  </div>;
}
