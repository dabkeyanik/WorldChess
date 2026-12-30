// Runs after `vite build`. Writes plain HTML pages that search engines and link
// previews can read without running JavaScript: one page per country (its rules
// and its Learn openings), a page listing every country, robots.txt and
// sitemap.xml. It also puts a short text summary inside the app's empty
// <div id="root">, which React replaces as soon as the app starts.
//
// The rules and openings come from the same files the app uses
// (src/models/countryDescriptions.ts and src/data/openings.json), so the pages
// never drift from the game.
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const dist = join(root, 'dist');
const SITE = (process.env.SITE_URL || 'https://worldchess.onrender.com').replace(/\/$/, '');

// countryDescriptions.ts is a plain object literal with type annotations; strip
// the TypeScript and evaluate the literal.
function loadCountries() {
  const src = readFileSync(join(root, 'src/models/countryDescriptions.ts'), 'utf8');
  const start = src.indexOf('{', src.indexOf('export const COUNTRY_DESCRIPTIONS'));
  const literal = src.slice(start, src.lastIndexOf('}') + 1);
  return new Function('BLACK_PAWN', `return (${literal});`)('♟');
}

// What each country is known for, and the piece art that shows it.
const PROFILE = {
  USA: ['Tanks that take two attackers to capture', 'tank-rook'],
  UK: ['A king that moves like a queen, and no queen', 'uk-king'],
  FRANCE: ['Napoléon, a king that also jumps like a knight', 'napoleon-king'],
  GERMANY: ['Exploding knights', 'explosive-knight'],
  RUSSIA: ['Backward pawns and a nesting-doll queen', 'russia-king'],
  INDIA: ['Shielded knights and extra pawns', 'shield-knight'],
  VATICAN_CITY: ['Four bishops and a Pope who steps two squares', 'pope-king'],
  SAUDI_ARABIA: ['Exploding bishops and four knights', 'desert-bishop'],
  JEFF: ['A nuclear queen that destroys a 5×5 area', 'nuclear-queen'],
  NDONGO: ['Two queens and no king', 'ndongo-queen'],
  JAPAN: ['Six exploding bishops', 'sakura-bishop'],
  AUSTRALIA: ['Backward pawns and poisoned bishops', 'poison-bishop'],
  MEXICO: ['Pawn walls and pieces that pass through pawns', 'wall-pawn'],
  COLOMBIA: ['El Dorado, a secret piece racing to a hidden square', 'queen'],
  NORMAL: ['Standard chess rules', 'king'],
};

const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const slug = (key) => key.toLowerCase().replace(/_/g, '-');
const pieceImg = (art) => `/assets/pieces/generated/white-${art}.png`;

const STYLE = `
:root{color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;background:#0b1220;color:#d9e0ea;font:17px/1.6 Georgia,'Times New Roman',serif}
a{color:#79dca2}
.wrap{max-width:880px;margin:0 auto;padding:28px 22px 64px}
nav.top{display:flex;justify-content:space-between;align-items:center;gap:16px;padding-bottom:18px;border-bottom:1px solid rgba(214,188,121,.25)}
nav.top a.brand{color:#eef2f4;text-decoration:none;font-size:20px;letter-spacing:.04em}
nav.top a.brand small{display:block;color:#79dca2;font:700 10px/1 system-ui,sans-serif;letter-spacing:.2em}
.play{display:inline-block;padding:10px 18px;border:1px solid #d6bc79;color:#0b1220;background:#d6bc79;text-decoration:none;font:600 14px/1 system-ui,sans-serif;letter-spacing:.04em;border-radius:4px}
h1{font-weight:500;font-size:40px;line-height:1.15;margin:36px 0 8px;color:#eef2f4}
h2{font-weight:500;font-size:26px;margin:40px 0 12px;color:#eef2f4}
h3{font-size:19px;margin:0 0 4px;color:#eef2f4}
.lede{color:#b6bed0;font-size:19px;margin:0 0 24px}
.hero{display:flex;gap:24px;align-items:center}
.hero img{width:120px;height:120px;object-fit:contain;flex:none}
ul.rules li{margin:0 0 10px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:14px;padding:0;list-style:none}
.grid a{display:flex;gap:12px;align-items:center;padding:12px;border:1px solid rgba(214,188,121,.22);border-radius:6px;text-decoration:none;color:#d9e0ea;height:100%}
.grid a:hover{border-color:#d6bc79}
.grid img{width:48px;height:48px;object-fit:contain;flex:none}
.grid strong{display:block;color:#eef2f4;font-weight:500}
.grid span{font-size:14px;color:#9aa6ba;line-height:1.35}
.opening{padding:14px 0;border-top:1px solid rgba(214,188,121,.15)}
.opening p{margin:4px 0 0;color:#b6bed0}
.meta{font:13px/1.4 system-ui,sans-serif;color:#79dca2;letter-spacing:.03em}
footer{margin-top:56px;padding-top:18px;border-top:1px solid rgba(214,188,121,.25);font-size:14px;color:#9aa6ba}
@media(max-width:560px){h1{font-size:31px}.hero{flex-direction:column;align-items:flex-start}}
`;

function page({ path, title, description, body, jsonLd }) {
  const url = `${SITE}${path}`;
  return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(title)}</title>
<meta name="description" content="${esc(description)}">
<link rel="canonical" href="${url}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="WorldChess">
<meta property="og:title" content="${esc(title)}">
<meta property="og:description" content="${esc(description)}">
<meta property="og:url" content="${url}">
<meta property="og:image" content="${SITE}/og-image.jpg">
<meta name="twitter:card" content="summary_large_image">
<meta name="theme-color" content="#0b1220">
<link rel="icon" href="/favicon.ico" sizes="any">
<link rel="icon" type="image/png" href="/favicon-32.png">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
${jsonLd ? `<script type="application/ld+json">${JSON.stringify(jsonLd)}</script>` : ''}
<style>${STYLE}</style>
</head>
<body>
<div class="wrap">
<nav class="top"><a class="brand" href="/"><small>WORLD CHESS</small>WorldChess</a><a class="play" href="/">Play free</a></nav>
${body}
<footer><a href="/countries/">All countries</a> · <a href="/">Play WorldChess</a> · <a href="https://github.com/dabkeyanik/WorldChess">Source on GitHub</a></footer>
</div>
</body>
</html>
`;
}

const breadcrumb = (items) => ({
  '@context': 'https://schema.org',
  '@type': 'BreadcrumbList',
  itemListElement: items.map(([name, path], i) => ({ '@type': 'ListItem', position: i + 1, name, item: `${SITE}${path}` })),
});

function write(path, html) {
  const file = join(dist, path, 'index.html');
  mkdirSync(dirname(file), { recursive: true });
  writeFileSync(file, html);
}

const countries = loadCountries();
const openings = JSON.parse(readFileSync(join(root, 'src/data/openings.json'), 'utf8')).openings;
const order = Object.keys(PROFILE).filter((k) => countries[k]);
for (const k of Object.keys(countries)) if (!PROFILE[k]) throw new Error(`build-seo: no profile for ${k}`);

const card = (k) => `<li><a href="/countries/${slug(k)}/"><img src="${pieceImg(PROFILE[k][1])}" alt="" loading="lazy"><div><strong>${esc(countries[k].name)}</strong><span>${esc(PROFILE[k][0])}</span></div></a></li>`;

// One page per country.
for (const k of order) {
  const c = countries[k];
  const [tagline, art] = PROFILE[k];
  const own = openings.filter((o) => o.country === k);
  const sides = ['white', 'black'].map((side) => {
    const list = own.filter((o) => o.side === side);
    if (!list.length) return '';
    return `<h3 style="margin-top:22px">As ${side === 'white' ? 'White' : 'Black'}</h3>` + list.map((o) => `
<div class="opening"><h3>${esc(o.name)} <span class="meta">1.${side === 'black' ? '..' : ''} ${esc(o.first)}${o.resembles ? ` · like the ${esc(o.resembles)}` : ''}</span></h3><p>${esc(o.idea)}</p></div>`).join('');
  }).join('');
  const isNormal = k === 'NORMAL';
  const title = isNormal ? 'Normal chess in WorldChess: play standard chess against any country' : `${c.name} chess variant: ${tagline} | WorldChess`;
  const description = `${c.name} in WorldChess: ${c.rules.slice(0, 2).join('. ')}.`.replace(/\.\./g, '.').slice(0, 300);
  write(`countries/${slug(k)}`, page({
    path: `/countries/${slug(k)}/`,
    title,
    description,
    jsonLd: breadcrumb([['WorldChess', '/'], ['Countries', '/countries/'], [c.name, `/countries/${slug(k)}/`]]),
    body: `
<div class="hero"><img src="${pieceImg(art)}" alt="${esc(c.name)} signature piece"><div>
<h1>${esc(c.name)}: ${esc(tagline.charAt(0).toLowerCase() + tagline.slice(1))}</h1>
<p class="lede">${isNormal ? 'The classic game, with no special rules, playable against any of the other 14 countries.' : `How ${esc(c.name)} changes the rules of chess in WorldChess, and how to open with it.`}</p>
</div></div>
<h2>Rules</h2>
<ul class="rules">${c.rules.map((r) => `<li>${esc(r)}</li>`).join('')}</ul>
<p>Every other rule is standard chess, except that WorldChess has no check or checkmate: you win by capturing the enemy king.</p>
<p><a class="play" href="/">Play ${esc(c.name)} free</a></p>
${own.length ? `<h2>Openings for ${esc(c.name)}</h2><p>From the in-game Learn section, where each opening comes with example games played by the WorldChess engine.</p>${sides}` : ''}
<h2>Other countries</h2>
<ul class="grid">${order.filter((x) => x !== k).map(card).join('')}</ul>`,
  }));
}

// Country index.
const indexDescription = 'All 15 WorldChess countries and their rules: exploding knights, a nuclear queen, tanks, Napoléon, a two-queen army, poisoned bishops and more. Play free in your browser.';
write('countries', page({
  path: '/countries/',
  title: 'Chess variant rules for all 15 countries | WorldChess',
  description: indexDescription,
  jsonLd: breadcrumb([['WorldChess', '/'], ['Countries', '/countries/']]),
  body: `
<h1>Chess with 15 countries' rules</h1>
<p class="lede">In WorldChess each player picks a country, and every country changes chess: different armies, pieces with new powers, and rules that break the usual game. There is no check or checkmate; you win by capturing the enemy king.</p>
<p><a class="play" href="/">Play free in your browser</a></p>
<h2>Countries</h2>
<ul class="grid">${order.map(card).join('')}</ul>
<h2>How a game works</h2>
<ul class="rules">
<li>Each side picks a country; both countries' rules apply at once, so a German player's exploding knights face, say, India's shielded knights.</li>
<li>Play a friend with an invite link, queue for a ranked or casual match, or play a bot at one of several levels.</li>
<li>After the game, Game Review grades every move (Brilliant to Blunder) with an engine that understands each country's rules.</li>
</ul>`,
}));

// The app shell: real metadata is in index.html; add crawlable text inside #root.
const shellPath = join(dist, 'index.html');
const shell = readFileSync(shellPath, 'utf8');
const fallback = `<div id="root"><div style="max-width:760px;margin:0 auto;padding:48px 22px;color:#d9e0ea;font:17px/1.6 Georgia,serif">
<h1 style="font-weight:500;color:#eef2f4">WorldChess: chess variants with 15 countries' rules</h1>
<p>Pick a country and play chess with its rules: exploding knights, a nuclear queen, tanks that take two attackers to capture, a king that jumps like a knight and more. Play friends, ranked matches or bots in your browser, then get every move graded by Game Review.</p>
<ul>${order.map((k) => `<li><a style="color:#79dca2" href="/countries/${slug(k)}/">${esc(countries[k].name)}</a>: ${esc(PROFILE[k][0])}</li>`).join('')}</ul>
<p>Loading the game…</p>
</div></div>`;
if (!shell.includes('<div id="root"></div>')) throw new Error('build-seo: empty #root not found in dist/index.html');
writeFileSync(shellPath, shell.replace('<div id="root"></div>', fallback));

// robots.txt and sitemap.xml.
const today = new Date().toISOString().slice(0, 10);
const urls = ['/', '/countries/', ...order.map((k) => `/countries/${slug(k)}/`)];
writeFileSync(join(dist, 'sitemap.xml'), `<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
${urls.map((u) => `  <url><loc>${SITE}${u}</loc><lastmod>${today}</lastmod></url>`).join('\n')}
</urlset>
`);
writeFileSync(join(dist, 'robots.txt'), `User-agent: *
Disallow: /api/
Allow: /

Sitemap: ${SITE}/sitemap.xml
`);

console.log(`build-seo: ${order.length} country pages, /countries/, sitemap (${urls.length} URLs), robots.txt`);
