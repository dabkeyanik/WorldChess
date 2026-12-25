import React, { useMemo, useState } from 'react';
import { COUNTRY_DESCRIPTIONS } from '../models/countryDescriptions';
import UiIcon from './UiIcon';
import './CountryCodex.css';
import useEscapeToClose from './useEscapeToClose';

const FEATURE_LABELS: Record<string, string> = {
  USA: 'Fortified', UK: 'Royal power', FRANCE: 'Unorthodox', GERMANY: 'Blast',
  RUSSIA: 'Resilient', INDIA: 'Protected', VATICAN_CITY: 'Royal reach',
  SAUDI_ARABIA: 'Blast', JEFF: 'Nuclear', NDONGO: 'Two royals', JAPAN: 'Bishop storm',
  AUSTRALIA: 'Poison', MEXICO: 'Terrain', NORMAL: 'Classic', COLOMBIA: 'Secret mission',
};
const COUNTRY_CODES: Record<string, string> = {
  USA: 'US', UK: 'GB', FRANCE: 'FR', GERMANY: 'DE', RUSSIA: 'RU', INDIA: 'IN',
  VATICAN_CITY: 'VA', SAUDI_ARABIA: 'SA', JEFF: 'JF', NDONGO: 'ND', JAPAN: 'JP',
  AUSTRALIA: 'AU', MEXICO: 'MX', COLOMBIA: 'CO', NORMAL: '—',
};

export default function CountryCodex({ onClose }: { onClose: () => void }) {
  useEscapeToClose(onClose);
  const [query, setQuery] = useState('');
  const [selected, setSelected] = useState('USA');
  const countries = useMemo(() => Object.entries(COUNTRY_DESCRIPTIONS)
    .filter(([, d]) => d.name.toLowerCase().includes(query.toLowerCase())), [query]);
  const active = COUNTRY_DESCRIPTIONS[selected] ?? countries[0]?.[1];

  return (
    <div className="codex-overlay" role="dialog" aria-modal="true" aria-label="World Codex" onClick={event => event.target === event.currentTarget && onClose()}>
      <section className="codex-shell">
        <button className="codex-close" onClick={onClose} aria-label="Close World Codex">×</button>
        <header className="codex-hero">
          <span className="codex-kicker">Rules intelligence</span>
          <h2>World Codex</h2>
          <p>Every nation rewrites the board. Study its power before you enter the arena.</p>
          <div className="codex-stats"><strong>{Object.keys(COUNTRY_DESCRIPTIONS).length}</strong> playable rule sets</div>
        </header>
        <div className="codex-body">
          <aside className="codex-index">
            <label className="codex-search">
              <span>Find a nation</span>
              <input value={query} onChange={e => setQuery(e.target.value)} placeholder="Search…" />
            </label>
            <div className="codex-country-list">
              {countries.map(([key, d]) => (
                <button key={key} className={key === selected ? 'is-active' : ''} onClick={() => setSelected(key)}>
                  <span className="codex-flag">{COUNTRY_CODES[key]}</span>
                  <span><strong>{d.name}</strong><small>{FEATURE_LABELS[key]}</small></span>
                </button>
              ))}
            </div>
          </aside>
          {active && <article className="codex-detail">
            <div className="codex-detail-heading">
              <span className="codex-detail-flag">{COUNTRY_CODES[selected]}</span>
              <div><span>{FEATURE_LABELS[selected]}</span><h3>{active.name}</h3></div>
            </div>
            <ol className="codex-rules">
              {active.rules.map((rule, index) => <li key={rule}><span>{String(index + 1).padStart(2, '0')}</span><p>{rule}</p></li>)}
            </ol>
            <div className="codex-note"><UiIcon name="eye" size={18} /><span>These rules are enforced by the game engine and reflected directly on the board.</span></div>
          </article>}
        </div>
      </section>
    </div>
  );
}
