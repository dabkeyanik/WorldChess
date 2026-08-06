import React, { useEffect, useState } from 'react';
import { authApi, PublicProfile } from '../utils/authApi';
import './ProfilePage.css';

const ago=(stamp:number)=>{const seconds=Math.max(0,Date.now()/1000-stamp);if(seconds<60)return 'just now';if(seconds<3600)return `${Math.floor(seconds/60)}m ago`;if(seconds<86400)return `${Math.floor(seconds/3600)}h ago`;return `${Math.floor(seconds/86400)}d ago`};

export default function ProfilePage({username,isMine,onClose,onLogout,onAnalyze,onViewProfile}:{username:string;isMine:boolean;onClose:()=>void;onLogout?:()=>void;onAnalyze:(gameId:number)=>void;onViewProfile:(username:string)=>void}){
  const [profile,setProfile]=useState<PublicProfile|null>(null),[error,setError]=useState(''),[search,setSearch]=useState('');
  useEffect(()=>{setProfile(null);setError('');authApi.getPublicProfile(username).then(setProfile).catch(()=>setError('That player could not be found.'))},[username]);
  const find=(e:React.FormEvent)=>{e.preventDefault();const value=search.trim();if(value){onViewProfile(value);setSearch('')}};
  const gameList=(games:PublicProfile['games'],empty:string)=><div className="profile-games">{games.length?games.map(game=><article key={game.id} className={`profile-game profile-game--${game.outcome}`}><b>{game.outcome[0].toUpperCase()}</b><div><button className="profile-opponent" onClick={()=>onViewProfile(game.opponent)}>vs {game.opponent}</button><small>Played as {game.color} · {ago(game.played_at)}</small></div><span>{game.game_type==='ranked'&&game.change!=null?`${game.change>=0?'+':''}${game.change}`:'Unrated'}</span><button onClick={()=>onAnalyze(game.id)}>Review again</button></article>):<p className="profile-no-games">{empty}</p>}</div>;
  return <div className="profile-page">
    <main className="profile-shell">
      <header><button onClick={onClose}>← Arena</button><form onSubmit={find}><input value={search} onChange={e=>setSearch(e.target.value)} placeholder="Find a player" aria-label="Find a player"/><button>View profile</button></form></header>
      {error?<section className="profile-empty"><h1>Player not found</h1><p>Check the username and try again.</p></section>:!profile?<section className="profile-empty"><p>Loading player record…</p></section>:<>
        <section className="profile-hero"><div className="profile-mark">♔</div><div><small>WORLD CHESS PLAYER</small><h1>{profile.username}</h1><p>{profile.last_seen&&Date.now()/1000-profile.last_seen<120?'Online now':`Last seen ${ago(profile.last_seen)}`}</p></div><div className="profile-rating"><small>RATING</small><strong>{profile.rating}</strong><span>± {profile.rating_deviation}</span></div></section>
        <section className="profile-record"><div><strong>{profile.games_played}</strong><span>Games</span></div><div><strong>{profile.wins}</strong><span>Wins</span></div><div><strong>{profile.draws}</strong><span>Draws</span></div><div><strong>{profile.losses}</strong><span>Losses</span></div></section>
        <section className="profile-history"><header><div><small>PUBLIC RECORD</small><h2>Match history</h2></div><span>{profile.games_played?`${Math.round(profile.wins/profile.games_played*100)}% overall win rate`:'No completed games'}</span></header><div className="profile-history-groups"><section><header><div><small>RATED PLAY</small><h3>Ranked games</h3></div><span>{profile.games.filter(g=>g.game_type==='ranked').length}</span></header>{gameList(profile.games.filter(g=>g.game_type==='ranked'),'No ranked games yet.')}</section><section><header><div><small>UNRATED PLAY</small><h3>Casual games</h3></div><span>{profile.games.filter(g=>g.game_type!=='ranked').length}</span></header>{gameList(profile.games.filter(g=>g.game_type!=='ranked'),'No casual games yet.')}</section></div></section>
        {isMine&&onLogout&&<button className="profile-logout" onClick={onLogout}>Log out of World Chess</button>}
      </>}
    </main>
  </div>
}
