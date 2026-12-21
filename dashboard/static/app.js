// The Dashboard. One state from the server, drawn as screens; every button is a data-do attribute.
import { esc, inline } from './figures.js';
import { read, draw, choices, fold, opened, prose, withNote } from './doc.js';
import { split, pin, selecting } from './parts.js';
import { newCard } from './newcard.js';
import { editCard } from './editcard.js';

const $ = (s, at = document) => at.querySelector(s), $$ = (s, at = document) => [...at.querySelectorAll(s)];
const keep = { get: (k, or) => { try { return JSON.parse(localStorage.getItem(k)) ?? or; } catch { return or; } }, set: (k, v) => localStorage.setItem(k, JSON.stringify(v)) };
const COLUMNS = ['Inbox', 'Assigned', 'Planning', 'Building', 'Review', 'Shipping', 'Done'];
const TABS = [['plan', 'Plan'], ['result', 'Result'], ['files', 'Files'], ['comments', 'Comments'], ['ci', 'CI']];
const TYPES = [['work', 'Work'], ['personal', 'Personal'], ['research', 'Research']];
const ui = { types: keep.get('types', ['work', 'personal']), view: keep.get('view', 'board'), rview: keep.get('rview', 'list'), sort: 'queue', filter: 'all', q: '', done: false, menu: null, at: null, rsel: null };
const lists = { ops: null, archive: null }; // what the board leaves out: read when opened, and again when its count changes
let state = null, card = null, reviews = null, lost = false, form = null; // form: the open Edit form, told of each new state
const busy = new Set(), extra = {}; // extra: files and pull request, by card

// ---------- talking to the server ----------

async function get(path) {
  const answer = await fetch(path, { headers: { Accept: 'application/json' } });
  const body = await answer.json();
  if (!answer.ok) throw Error(body.error || `The server said ${answer.status}`);
  return body;
}
async function post(path, body = {}) {
  const answer = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Shipyard': '1' }, body: JSON.stringify(body) });
  const got = await answer.json();
  if (!answer.ok) throw Error(got.error || `The server said ${answer.status}`);
  return got;
}

let toastTimer;
function toast(text, tone = '', stay = false) {
  const el = $('#toast');
  el.className = `show ${tone}`; el.textContent = text;
  clearTimeout(toastTimer);
  if (!stay) toastTimer = setTimeout(() => { el.className = ''; }, tone === 'red' ? 9000 : 4000);
}

// ---------- where we are ----------

function here() {
  const p = location.pathname.split('/').filter(Boolean);
  if (p[0] === 'card' && p[1]) return TABS.some(([t]) => t === p[2]) ? { screen: 'page', id: p[1], tab: p[2] } : { screen: 'cards', id: p[1] };
  if (p[0] === 'attention') return { screen: 'attention', id: ui.at };
  if (p[0] === 'archive') return { screen: 'archive', id: p[1] };
  if (p[0] === 'ops') return { screen: 'ops' };
  if (p[0] === 'reviews') return { screen: 'reviews' };
  return { screen: 'cards' };
}
function go(path) { history.pushState(null, '', path); ui.menu = null; scrollTo(0, 0); open(); }

const seen = {}; // each card as it was last read, to show at once while it is read again
/** Show where we are with what is known already, then read it fresh. A press never waits for the server to be seen. */
function open() {
  const id = here().id;
  if (state) {
    const brief = id && [...state.cards, ...(lists.archive || [])].find((c) => c.id === id);
    card = !id ? null : seen[id] || (brief ? { ...brief, peek: true } : null);
    paint();
  }
  return refresh();
}
const readCard = (id) => get(`/api/card/${id}`).then((c) => (seen[id] = c), (e) => ({ missing: e.message, id }));

async function refresh() {
  try {
    const asked = here().id, [now, early] = await Promise.all([get('/api/state'), asked ? readCard(asked) : null]);
    state = now;
    const at = here();
    if (at.screen === 'attention') { const list = waiting(); if (!list.some((c) => c.id === ui.at)) ui.at = list[0]?.id || null; at.id = ui.at; }
    const got = !at.id ? null : at.id === asked ? early : await readCard(at.id);
    if (at.id !== here().id && (at.id || here().id)) return; // somewhere else by now, and that press reads its own
    card = got;
    if (at.screen in lists) await load(at.screen);
    else if (at.screen === 'cards' && ui.q.trim()) await load('archive'); // to say what the search finds there
    if (at.screen === 'reviews' && !reviews && !unread) readReviews();
    if (at.screen === 'page' && card && !card.missing) {
      const want = at.tab === 'files' ? 'files' : at.tab === 'comments' || at.tab === 'ci' ? 'pull' : null;
      if (want && !extra[at.id]?.[want]) { paint(); extra[at.id] = { ...extra[at.id], [want]: await get(`/api/card/${at.id}/${want}`).catch((e) => ({ error: e.message })) }; }
    }
    lost = false;
  } catch (e) { lost = e.message; }
  paint();
}

let reading = null, unread = ''; // the one request for reviews under way, and why the last one failed
/** Reading the code host takes seconds, so it runs beside everything else, and never twice at once. */
function readReviews(fresh) {
  reading ??= get(`/api/reviews${fresh ? '?fresh' : ''}`).then((r) => { reviews = r; unread = ''; return true; }, (e) => { unread = e.message; return false; }).finally(() => { reading = null; paint(); });
  return reading;
}

async function load(which) {
  if (lists[which]?.length === state.counts[which]) return;
  if (!lists[which]) paint();
  lists[which] = (await get(`/api/${which}`)).rows;
}

// ---------- small pieces ----------

const ago = (iso) => { const m = Math.max(0, (Date.now() - new Date(iso)) / 60000); return m < 1 ? 'now' : m < 60 ? `${Math.floor(m)}m` : m < 1440 ? `${Math.floor(m / 60)}h` : `${Math.floor(m / 1440)}d`; };
const when = (iso) => new Date(iso).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
const name = (who) => ({ person: 'You', duet: 'Claude Duet', liaison: 'The liaison', session: 'The session', watcher: 'The PR watcher', shipyard: 'Shipyard', loop: 'The loop', runner: 'The session' }[who] || who);
const btn = (b, main) => `<button type="button" class="btn${main ? ' pri' : ''}" data-do="${b.do}" ${b.to ? `data-to="${esc(b.to)}"` : ''} ${busy.has(card?.id) && b.do !== 'go' ? 'disabled' : ''}>${esc(b.label)}</button>`;
const ofType = (c) => ui.types.includes(c.type);
const waiting = () => state.cards.filter((c) => c.waits); // every type, whatever the board shows
const inRepos = (c) => c.repos.join(' + ');
const todo = (c) => c.type === 'personal' && !c.repo; // a task of the person's own, with no session

function put(el, html) {
  // Redraw only what changed, and keep what a person was doing: scroll, open folds, typed text.
  if (el._html === html) return false;
  const scrolls = $$('[data-keep]', el).map((e) => [e.dataset.keep, e.scrollTop, e.scrollLeft]);
  const open = new Set($$('details[open][data-k]', el).map((e) => e.dataset.k));
  const focus = el.contains(document.activeElement) && document.activeElement.id, caret = focus && document.activeElement.selectionStart;
  const typed = $$('input[id],textarea[id]', el).map((e) => [e.id, e.value]);
  el.innerHTML = html; el._html = html;
  for (const [k, top, left] of scrolls) { const e = $(`[data-keep="${k}"]`, el); if (e) { e.scrollTop = top; e.scrollLeft = left; } }
  for (const e of $$('details[data-k]', el)) if (open.has(e.dataset.k)) e.open = true;
  for (const [id, value] of typed) { const e = document.getElementById(id); if (e) e.value = value; }
  if (focus) { const e = document.getElementById(focus); e?.focus(); try { e?.setSelectionRange(caret, caret); } catch { /* not a text field */ } }
  return true;
}

const ICON = {
  mark: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="5" r="2"/><path d="M12 7v14M5 12H3a9 9 0 0 0 18 0h-2M8 11h8"/></svg>',
  sun: '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>',
  moon: '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>',
};

// ---------- the frame ----------

function paint() {
  if (state) form?.see(state);
  const at = here(), light = document.documentElement.classList.contains('light');
  document.documentElement.classList.toggle('personal', at.screen === 'page' && card?.space === 'personal');
  if (!state) { put($('#body'), `<p class="empty">${lost ? `The Dashboard server is not answering: ${esc(lost)}` : 'Loading'}</p>`); return; }
  const n = waiting().length, open = state.cards.filter((c) => ofType(c) && c.column !== 'Done').length, r = reviews ? reviewRows().filter((x) => x.col === 'Detected').length : 0;
  const link = (path, label, on, count, tone = '') => `<a class="rl${on ? ' on' : ''}" href="${path}" data-link ${on ? 'aria-current="page"' : ''}>${label}${count ? `<span class="cnt ${tone}">${count}</span>` : ''}</a>`;
  put($('#rail'), `<div class="brand"><span class="mk">${ICON.mark}</span>Shipyard</div>
    ${link('/attention', 'Attention', at.screen === 'attention', n, 'youc')}${link('/', 'Cards', ['cards', 'page', 'ops', 'archive'].includes(at.screen), open)}${link('/reviews', 'Reviews', at.screen === 'reviews', r)}`);
  const screen = { attention: 'Attention', reviews: 'Reviews', ops: 'Ops log', archive: 'Archive' }[at.screen] || 'Cards';
  const sessions = `${state.working} session${state.working === 1 ? '' : 's'}`;
  put($('#head'), `<span class="sp">${screen}</span><span class="gap"></span>
    <span class="pill" title="${state.backup ? esc(state.backup) : state.loop ? 'New cards start and pull requests are checked by themselves' : 'Nothing starts queued cards or checks pull requests. Start it with: shipyard loop'}"><span class="dot ${lost || state.backup ? 'red' : state.loop ? '' : 'off'}"></span>${lost ? 'server not answering' : state.backup ? 'backup failing' : `${state.loop ? 'loop on' : 'loop off'} · ${sessions}`}</span>

    <button type="button" class="ibtn" data-do="theme" aria-label="Switch to ${light ? 'dark' : 'light'} theme">${light ? ICON.moon : ICON.sun}</button>`);
  document.body.dataset.screen = at.screen;
  document.body.classList.toggle('withcard', ['cards', 'archive'].includes(at.screen) && !!at.id);
  const body = $('#body');
  if (at.screen === 'page') return page(body, at);
  document.title = 'Shipyard';
  body._page = null;
  put(body, { cards, attention, reviews: reviewScreen, ops: opsLog, archive }[at.screen](at));
  place();
}

/** Put the open menu by its button, whole and on screen: below and to the right, else where it fits.
    It is fixed to the window, so the panel it belongs to cannot cut it off. */
function place() {
  const open = $('.menu');
  if (!open) return;
  const by = open.previousElementSibling.getBoundingClientRect(), bar = $('#rail').getBoundingClientRect(), gap = 8;
  const floor = (bar.top > 0 ? bar.top : innerHeight) - gap; // a phone has its bar at the bottom
  open.style.maxHeight = `${floor - gap}px`;
  const below = by.bottom + 6, above = by.top - 6 - open.offsetHeight;
  const top = below + open.offsetHeight <= floor ? below : above >= gap ? above : floor - open.offsetHeight;
  open.style.top = `${Math.max(gap, top)}px`;
  open.style.left = `${Math.max(gap, Math.min(by.left, document.documentElement.clientWidth - gap - open.offsetWidth))}px`;
}
addEventListener('resize', place);
addEventListener('scroll', place, true);

const menu = (key, label, items) => `<span class="mwrap"><button type="button" class="fbtn" data-do="menu" data-to="${key}" aria-expanded="${ui.menu === key}">${label}<span class="t3">▾</span></button>${ui.menu === key ? `<span class="menu">${items.map(([v, l, on]) => `<button type="button" class="mi${on ? ' on' : ''}" data-do="choose" data-to="${key}=${esc(v)}">${esc(l)}</button>`).join('')}</span>` : ''}</span>`;

// ---------- cards ----------

/** Of the types shown, those the search finds. */
function found(list) {
  const q = ui.q.trim().toLowerCase();
  return list.filter((c) => ofType(c) && (!q || `${c.id} ${c.title} ${inRepos(c)} ${c.story || ''} ${c.old_id || ''}`.toLowerCase().includes(q)));
}
function shownCards() {
  let list = found(state.cards);
  if (ui.filter === 'you') list = list.filter((c) => c.waits);
  else if (ui.filter !== 'all') list = list.filter((c) => c.repos.includes(ui.filter));
  if (ui.sort === 'new') list = [...list].sort((a, b) => b.updated.localeCompare(a.updated));
  return list;
}

const tile = (c, id) => `<button type="button" class="tile ${c.tone === 'red' ? 'blocked' : c.tone === 'you' ? 'you' : c.tone === 'work' ? 'work' : ''}${c.id === id ? ' open' : ''}" data-do="card" data-to="${c.id}">
  <span class="id">${c.id}</span><span class="ti">${esc(c.title)}</span>${c.word ? `<span class="st ${c.tone}">${esc(c.word)}</span>` : ''}<span class="me">${c.attended && !todo(c) && !['Shipping', 'Done'].includes(c.column) ? 'attended · ' : ''}${[c.type === 'work' ? '' : c.type, todo(c) ? '' : inRepos(c) || 'no repo'].filter(Boolean).map(esc).join(' · ')}</span></button>`;

/** Which types are shown. A type that is off still says when one of its cards waits on you. */
const types = (from = state.cards.filter((c) => c.column !== 'Done')) => `<div role="group" aria-label="Types shown" class="seg">${TYPES.map(([t, label]) => {
  const mine = from.filter((c) => c.type === t), on = ui.types.includes(t), hidden = on ? 0 : mine.filter((c) => c.waits).length;
  return `<button type="button" class="sw${on ? ' on' : ''}" aria-pressed="${on}" data-do="type" data-to="${t}"><span class="d"></span>${label}${hidden ? `<span class="cnt youc" title="${hidden} of these wait${hidden === 1 ? 's' : ''} on you">${hidden}<span class="vh"> waiting on you</span></span>` : mine.length ? `<span class="cnt">${mine.length}</span>` : ''}</button>`;
}).join('')}</div>`;

function cards(at) {
  const list = shownCards(), repos = [...new Set(state.spaces.flatMap((s) => s.repos))];
  const older = ui.q.trim() ? found(lists.archive || []).length : 0;
  const filterName = ui.filter === 'all' ? 'Filter' : ui.filter === 'you' ? 'Waits on you' : esc(ui.filter);
  const shown = ui.done ? list : list.filter((c) => c.column !== 'Done');
  const by = (col) => list.filter((c) => c.column === col);
  const asking = by('Done').filter((c) => c.word === 'follow up?').length;
  const board = () => `<div class="cols" data-keep="cols" style="grid-template-columns:${COLUMNS.map((c) => (c === 'Done' ? ui.done : by(c).length) ? 'minmax(194px,290px)' : '38px').join(' ')}">
    ${COLUMNS.map((c) => c === 'Done' && !ui.done ? `<button type="button" class="strip" data-do="done" aria-label="Show done cards"><span class="box">${by(c).length}</span>${asking ? `<span class="cnt youc" title="${asking} to follow up?">${asking}</span>` : ''}<span class="v">Done · show</span></button>`
    : by(c).length || c === 'Done' ? `<section class="col" aria-label="${c}"><div class="colh"><span class="n">${c}</span>${c === 'Done' ? '<button type="button" class="btn sm" data-do="done">Hide</button>' : ''}<span class="box">${by(c).length}</span></div><div class="tiles" data-keep="t-${c}">${by(c).map((x) => tile(x, at.id)).join('')}</div></section>`
      : `<div class="strip" aria-label="${c}, empty"><span class="box">0</span><span class="v">${c}</span></div>`).join('')}</div>`;
  const table = () => `<div class="tbl cardt"><table><thead><tr><th>Id</th><th>Title</th><th>Stage</th><th>Status</th><th>Repo</th><th>Story</th><th>Changed</th></tr></thead><tbody>
    ${shown.map((c) => `<tr class="${c.waits ? 'you' : ''}${c.id === at.id ? ' open' : ''}" data-do="card" data-to="${c.id}"><td class="mono">${c.id}</td><td><button type="button" class="plain" data-do="card" data-to="${c.id}">${esc(c.title)}</button></td><td>${c.column}</td><td class="st ${c.tone}">${esc(c.word)}</td><td>${esc(inRepos(c))}</td><td class="mono">${esc(c.story || '')}</td><td class="mono">${ago(c.updated)}</td></tr>`).join('')}</tbody></table></div>`;
  const groups = () => `<div class="groups">${COLUMNS.filter((c) => by(c).length && (c !== 'Done' || ui.done)).map((c) => `<h2 class="lbl">${c} · ${by(c).length}</h2>${by(c).map((x) => tile(x, at.id)).join('')}`).join('')}<button type="button" class="btn" data-do="done">${ui.done ? 'Hide' : 'Show'} done cards${!ui.done && asking ? ` · ${asking} to follow up?` : ''}</button></div>`;
  return `<div class="ctl">${views('cards')}<span class="gap"></span><button type="button" class="btn pri" data-do="new">New card</button></div>
    <div class="split"><section class="panel" aria-label="Cards">
      <div class="find"><input id="q" class="search" type="search" aria-label="Search cards" placeholder="Search by title, id, repo or story" value="${esc(ui.q)}">${types()}
        ${menu('filter', filterName, [['all', 'All cards', ui.filter === 'all'], ['you', 'Waits on you', ui.filter === 'you'], ...repos.map((x) => [x, x, ui.filter === x])])}
        ${menu('sort', 'Sort', [['queue', 'Queue order', ui.sort === 'queue'], ['new', 'Last changed first', ui.sort === 'new']])}
        ${menu('view', ui.view === 'board' ? 'Board' : 'Table', [['board', 'Board', ui.view === 'board'], ['table', 'Table', ui.view === 'table']])}</div>
      <div class="sortline">${shown.length} card${shown.length === 1 ? '' : 's'} · ${ui.sort === 'queue' ? 'queue order' : 'last changed first'}${older ? ` · <a href="/archive" data-link>${older} more in the Archive</a>` : ''}</div>
      <div class="wide">${ui.view === 'board' ? board() : table()}</div><div class="narrow">${groups()}</div>
      ${list.length ? '' : `<p class="empty">${ui.types.length ? 'No cards here. "New card" files one in the Inbox.' : 'Every type is off. Turn one on to see its cards.'}</p>`}
    </section>${at.id ? pane(card, '/') : ''}</div>`;
}

const views = (on) => `<nav class="seg" aria-label="Views of the cards">${[['cards', '/', 'Board'], ['ops', '/ops', 'Ops log'], ['archive', '/archive', 'Archive']].map(([k, path, label]) => `<a class="sw${k === on ? ' on' : ''}" href="${path}" data-link ${k === on ? 'aria-current="page"' : ''}>${label}</a>`).join('')}</nav>`;

// ---------- the Ops log: small runs already done ----------

function opsLog() {
  const q = ui.q.trim().toLowerCase(), rows = (lists.ops || []).filter((r) => !q || `${r.id} ${r.title} ${r.ask} ${r.ran} ${r.result}`.toLowerCase().includes(q));
  const days = Map.groupBy(rows, (r) => new Date(r.at).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' }));
  const part = (label, text, cls = '') => `<div class="lbl">${label}</div><div class="pre ${cls}">${esc(text)}</div>`;
  const row = (r) => `<details class="fold run" data-k="${r.id}"><summary><span class="mono t3 small">${new Date(r.at).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })}</span><span class="rt"><b>${esc(r.title)}</b><span class="t2 one">${esc(r.result)}</span></span></summary>
    <div class="in">${part('Asked', r.ask)}${part('What ran', r.ran, 'mono small')}${part('What came back', r.result)}<div class="mono t3 small">${r.id} · ${esc(name(r.by))}</div></div></details>`;
  return `<div class="ctl">${views('ops')}</div><div class="split"><section class="panel" aria-label="Ops log">
    <div class="find"><input id="q" class="search" type="search" aria-label="Search the Ops log" placeholder="Search what was asked, run or found" value="${esc(ui.q)}"></div>
    <div class="sortline">${rows.length} run${rows.length === 1 ? '' : 's'} · newest first</div>
    ${[...days].map(([day, list]) => `<h2 class="lbl day">${day}</h2>${list.map(row).join('')}`).join('')}
    ${rows.length ? '' : `<p class="empty">${!lists.ops ? 'Loading' : q ? 'No run matches that.' : 'Nothing logged yet. The liaison adds a line here after each small run it does for you.'}</p>`}</section></div>`;
}

// ---------- the Archive: cards that finished a while ago ----------

function archive(at) {
  const all = lists.archive || [], list = found(all), months = Map.groupBy(list, (c) => new Date(c.ended).toLocaleDateString('en-GB', { month: 'long', year: 'numeric' }));
  const row = (c) => `<button type="button" class="tile${c.id === at.id ? ' open' : ''}" data-do="go" data-to="/archive/${c.id}"><span class="id">${c.id}<span class="gap"></span>${new Date(c.ended).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })}</span><span class="ti">${esc(c.title)}</span><span class="me">${[c.type === 'work' ? '' : c.type, todo(c) ? '' : inRepos(c) || 'no repo', c.story].filter(Boolean).map(esc).join(' · ')}</span></button>`;
  return `<div class="ctl">${views('archive')}</div><div class="split"><section class="panel" aria-label="Archive">
    <div class="find"><input id="q" class="search" type="search" aria-label="Search the Archive" placeholder="Search by title, id, repo or story" value="${esc(ui.q)}">${types(all)}</div>
    <div class="sortline">${list.length} card${list.length === 1 ? '' : 's'} · finished more than ${state.done_days} days ago</div>
    ${[...months].map(([month, cards]) => `<h2 class="lbl day">${month} · ${cards.length}</h2><div class="rlist">${cards.map(row).join('')}</div>`).join('')}
    ${list.length ? '' : `<p class="empty">${!lists.archive ? 'Loading' : all.length ? 'No card here matches. A type may be off.' : `Nothing yet. A card comes here ${state.done_days} days after it finishes.`}</p>`}</section>${at.id ? pane(card, '/archive') : ''}</div>`;
}

// ---------- one card ----------

function status(c) {
  if (c.starting) return 'Starting: making its branch and worktree';
  if (c.waits) return c.waits.line;
  if (todo(c) && c.state === 'inbox') return 'To do';
  if (c.running) return c.state === 'planning' ? 'Writing the plan' : c.state === 'shipping' ? 'Handling news on the pull request' : 'Building';
  return { inbox: 'Not started', assigned: 'Queued: it starts when a session is free', planning: 'Planning, but no session is running', building: 'Building, but no session is running',
    shipping: c.places.some((p) => !p.pull.merged && !p.pull.dropped && p.pull.now?.ci === 'failed') ? 'A check failed on the pull request' : c.does.shipping, done: 'Done' }[c.state] || '';
}

function actions(c) {
  const kind = c.waits?.kind, prs = c.places.filter((p) => /^https:/.test(p.pull.url || '')).map((p) => ({ label: c.places.length > 1 ? `Open PR (${p.repo})` : 'Open PR', do: 'open', to: p.pull.url })), pr = prs[0];
  const plan = c.plan && { label: 'Open plan', do: 'go', to: `/card/${c.id}/plan` }, result = c.result && { label: 'Open result', do: 'go', to: `/card/${c.id}/result` };
  const talk = c.session && c.state !== 'done' && { label: 'Message session', do: 'tell' }, back = { label: 'Send back', do: 'send-back' };
  const edit = ['inbox', 'assigned'].includes(c.state) && !c.starting && { label: 'Edit', do: 'edit' }, rename = !['inbox', 'assigned'].includes(c.state) && { label: 'Change the title', do: 'rename' }, reask = ['planning', 'plan_ready'].includes(c.state) && { label: 'Change the request', do: 'reask' };
  let main = null, plain = [];
  if (c.starting) plain = [{ label: 'Add a note', do: 'note' }];
  else if (kind === 'plan') [main, plain] = [{ label: 'Approve plan', do: 'approve-plan' }, [back, plan]];
  else if (c.remarks && c.state === 'result_ready') [main, plain] = [{ label: 'Choose what to post', do: 'go', to: `/card/${c.id}/result` }, [back]];
  else if (kind === 'result') [main, plain] = [{ label: 'Approve result', do: 'approve-result' }, [back, result]];
  else if (kind === 'ship') [main, plain] = [{ label: 'Review and ship', do: 'go', to: `/card/${c.id}/comments` }, [talk, pr]];
  else if (kind === 'question') [main, plain] = [{ label: 'Answer', do: 'tell' }, [plan, result]];
  else if (kind === 'blocked' && c.state === 'result_ready') [main, plain] = [{ label: 'Approve again', do: 'approve-result' }, [back, result]];
  else if (kind === 'blocked' && c.state === 'shipping') [main, plain] = [{ label: 'Open comments', do: 'go', to: `/card/${c.id}/comments` }, [talk, pr]];
  else if (kind === 'blocked') [main, plain] = [{ label: 'Retry', do: 'resume' }, [edit, talk, plan]];
  else if (todo(c) && c.state === 'inbox') [main, plain] = [{ label: 'Mark done', do: 'finish' }, [edit, { label: 'Add a note', do: 'note' }]];
  else if (c.state === 'inbox' || c.state === 'assigned') [main, plain] = [{ label: c.state === 'inbox' ? 'Start' : 'Start now', do: 'start' }, [edit, { label: 'Add a note', do: 'note' }]];
  else if (c.state === 'shipping') [main, plain] = [result, [pr, talk]];
  else if (c.state === 'done') [main, plain] = [result || plan, [pr]];
  else if (c.running) [main, plain] = [null, [talk, plan]];
  else [main, plain] = [{ label: 'Resume', do: 'resume' }, [talk, plan]];
  plain = plain.filter(Boolean).slice(0, 2);
  const used = new Set([main, ...plain].filter(Boolean).map((b) => b.label));
  const more = [plan, result, ...prs, talk, c.pr && c.state !== 'done' && { label: c.places.length > 1 ? 'Check the PRs now' : 'Check the PR now', do: 'check' }, /^https:/.test(c.app || '') && { label: 'Open in the Claude app', do: 'open', to: c.app }, ...(c.moves || []).map((m) => ({ label: m.label, do: 'move', to: m.key })), c.session && { label: 'Copy the terminal command', do: 'copy', to: `claude attach ${c.session.slice(0, 8)}` },
    edit, reask, rename, { label: 'Add a note', do: 'note' }, c.state !== 'done' && { label: todo(c) ? 'Close without doing it' : 'Close without shipping', do: 'close' }].filter((b) => b && !used.has(b.label));
  return { main, plain, more };
}

/** What is left to do after it ships: ticked here, whatever the card's state. */
function laterSteps(c) {
  const { steps, left, ask: asks, follow } = c.later, off = busy.has(c.id) ? 'disabled' : '';
  if (!steps.length) return '';
  return `<div class="sec later"><div class="lbl">After this ships · ${left ? `${left} left` : 'all done'}</div>
    ${asks ? `<div class="askbox"><b>Follow up on ${left === 1 ? 'this step' : 'these steps'}?</b><div class="t2 small">Yes keeps the card here until ${left === 1 ? 'it is' : 'they are'} ticked. No lets it go to the Archive.</div><div class="acts"><button type="button" class="btn pri" data-do="follow" data-to="yes" ${off}>Yes, follow up</button><button type="button" class="btn" data-do="follow" data-to="no" ${off}>No</button></div></div>` : follow === null || !left ? '' : `<div class="t3 small">${follow ? 'You asked for a follow-up.' : 'No follow-up wanted.'}</div>`}
    ${steps.map((s) => `<div class="lstep${s.done ? ' did' : ''}"><button type="button" class="tickbox" role="checkbox" aria-checked="${!!s.done}" aria-label="${esc(s.title)}" data-do="tick" data-to="${esc(s.key)}" ${off}><span></span></button>
      <details data-k="later-${esc(s.key)}"><summary><b>${inline(s.title)}</b><span class="t3 small">${s.done ? `Ticked by ${esc(name(s.done.by)).replace(/^You$/, 'you').replace(/^The/, 'the')}, ${when(s.done.at)}` : s.waits ? `Waits for: ${inline(s.waits)}` : ''}</span></summary><div class="doc mini">${s.how.trim() ? stepHtml(s.how, c.id) : '<p class="t3">No more was written about it.</p>'}</div></details></div>`).join('')}</div>`;
}
/** A step's own words. Text to paste keeps its button. */
const stepHtml = (how, id) => how.split(/^(```copy[^\n]*\n[\s\S]*?\n```)\s*$/m).map((part) => {
  const m = part.match(/^```copy *([^\n]*)\n([\s\S]*?)\n```$/);
  return m ? `<div class="copybox"><div class="fighead"><b>${esc(m[1])}</b><span class="ctl2"><button type="button" class="btn sm" data-do="copy" data-to="${esc(m[2])}">Copy</button></span></div><pre>${esc(m[2])}</pre></div>` : part.trim() ? prose(part, id) : '';
}).join('');

const receipt = (c, what) => c.approvals.filter((a) => !what || a.what === what).map((a) => `${name(a.by)} approved the ${a.what === 'ship' ? 'replies and commits' : esc(a.what)} on ${when(a.at)}${a.how ? `, with ${esc(a.how)}` : ''}${a.said ? `: "${esc(a.said)}"` : ''}`);

/** The panel before its card is read: what the board knows, and the place of the rest. */
function peek(c, back) {
  const tone = c.waits ? (c.waits.kind === 'blocked' ? 'red' : 'you') : c.running ? 'ac' : c.tone || 't2';
  return `<aside class="pane" aria-label="Card ${c.id}" aria-busy="true"><div class="phead">
      <div class="ptop"><h2>${esc(c.title)}</h2>${back ? `<button type="button" class="btn sm" data-do="go" data-to="${back}" aria-label="Close card">✕</button>` : ''}</div>
      <div class="mono t3 small">${[c.id, c.story, c.column].filter(Boolean).map(esc).join(' · ')}</div>
      <div class="line ${tone}">${esc(c.waits?.line || c.word || c.column)}</div></div>
    <div class="sec peek"><i></i><i></i><i></i></div></aside>`;
}

function pane(c, back) {
  if (!c || c.missing) return `<aside class="pane"><p class="empty">${esc(c?.missing || 'Loading')}</p></aside>`;
  if (c.peek) return peek(c, back);
  const a = actions(c), tone = c.waits ? (c.waits.kind === 'blocked' ? 'red' : 'you') : c.running ? 'ac' : c.tone || 't2', got = receipt(c);
  const doc = (what) => c[what] && `<div class="sec"><div class="lbl">${what}</div><a class="doclink" href="/card/${c.id}/${what}" data-link>${esc(c[what].title)}</a></div>`;
  const several = c.places.length > 1, at = several ? c.places.flatMap((p) => [['Repo', p.repo], ['Base', p.base], ['Branch', p.branch], ['Worktree', p.worktree]]) : [['Repo', c.repo], ['Base', c.base], ['Branch', c.branch]];
  const facts = [['First title', c.first_title !== c.title && c.first_title], ...at, ['Story', c.story], ['Old card', c.old_id], ['Model', !todo(c) && c.model], ['Plan', !todo(c) && (c.attended ? 'waits for your approval' : 'goes straight on')], ['Worktree', !several && c.worktree], ['Card folder', c.folder], ['Filed', when(c.created)]];
  const t = c.evidence.tests;
  return `<aside class="pane" aria-label="Card ${c.id}" data-keep="pane-${c.id}"><div class="phead">
      <div class="ptop"><h2>${esc(c.title)}</h2>${back ? `<button type="button" class="btn sm" data-do="go" data-to="${back}" aria-label="Close card">✕</button>` : ''}</div>
      <div class="mono t3 small">${[c.id, c.story, c.column].filter(Boolean).map(esc).join(' · ')}</div>
      <div class="line ${tone}">${esc(status(c))}</div>
      ${c.running && c.live ? `<div class="live"><span class="mono ac">live</span> ${esc(c.live)}</div>` : ''}
      <div class="acts">${a.main ? btn(a.main, true) : ''}${a.plain.map((b) => btn(b)).join('')}<span class="mwrap"><button type="button" class="btn" data-do="menu" data-to="more" aria-expanded="${ui.menu === 'more'}">More ▾</button>${ui.menu === 'more' ? `<span class="menu">${a.more.map((b) => `<button type="button" class="mi" data-do="${b.do}" ${b.to ? `data-to="${esc(b.to)}"` : ''}>${esc(b.label)}</button>`).join('')}</span>` : ''}</span></div></div>
    ${['plan', 'result'].includes(c.waits?.kind) ? `<div class="sec"><div class="lbl">If you approve</div><div class="t2">${esc(c.does[c.waits.kind])}</div></div>` : ''}
    ${c.state === 'planning' ? `<div class="sec"><label class="switch"><input type="checkbox" role="switch" data-do="plan-switch" ${c.attended ? 'checked' : ''} ${busy.has(c.id) ? 'disabled' : ''}><span><b>Show me the plan first</b><span class="t2">${c.attended ? 'It stops when the plan is written, and waits for your yes.' : 'It goes straight on to building once the plan is written.'}</span></span></label></div>` : ''}
    ${got.length ? `<div class="sec"><div class="lbl">Receipt</div>${got.map((g) => `<div class="t2">${g}</div>`).join('')}</div>` : ''}
    ${laterSteps(c)}
    ${doc('result') || ''}${doc('plan') || ''}
    ${c.pr ? `<div class="sec"><div class="lbl">Pull request${several ? 's' : ''}</div>${c.places.map(({ repo, pull }) => pull.number ? `<div>${several ? `${esc(repo)} ` : ''}#${pull.number}${pull.merged ? ', merged' : pull.dropped ? ', declined, and the card goes on without it' : pull.now ? `, checks ${esc(pull.now.ci === 'none' ? 'not run' : pull.now.ci)} ${ago(pull.now.at)} ago` : ''}</div>` : `<div class="t3">${esc(repo)}: not changed</div>`).join('')}<div class="t3 small">New comments and failing checks wake the session by themselves${state.loop ? '' : ' once the loop runs. It is off now'}. Replies wait for your Ship.</div></div>` : ''}
    ${t ? `<div class="sec"><div class="lbl">Checked</div><div class="t2">${esc((t.runs ? t.tail.join(', ') : t.tail?.at(-1))?.replace(/^=+ | =+$/g, '') || `tests ended with ${t.exit}`)}</div></div>` : ''}
    <details class="fold" data-k="ask" ${['inbox', 'assigned'].includes(c.state) ? 'open' : ''}><summary><span class="lbl">What was asked</span></summary><div class="in"><div class="pre">${esc(c.ask)}</div>${['planning', 'plan_ready'].includes(c.state) ? `<div class="acts">${btn({ label: 'Change the request', do: 'reask' })}</div>` : ''}</div></details>
    <details class="fold" data-k="facts"><summary><span class="lbl">Facts</span></summary><dl class="in facts">${facts.filter((f) => f[1]).map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join('')}</dl></details>
    <details class="fold" data-k="notes"><summary><span class="lbl">Notes · ${c.notes.length}</span></summary><div class="in">${c.notes.map((n) => `<p class="t2"><b>${esc(name(n.by))}</b>, ${when(n.at)}<br>${esc(n.text)}</p>`).join('') || '<p class="t3">None yet.</p>'}</div></details>
    <details class="fold" data-k="events"><summary><span class="lbl">Events · last ${c.events.length}</span></summary><div class="in">${[...c.events].reverse().map((e) => `<div class="ev"><span class="mono t3">${ago(e.at)}</span><span class="t2"><b>${esc(name(e.by))}</b> ${esc(e.kind.replaceAll('_', ' '))}${e.to ? ` to ${esc(e.to.replace('_', ' '))}` : ''}${e.text ? `: ${esc(e.text)}` : ''}</span></div>`).join('')}</div></details></aside>`;
}

// ---------- attention ----------

function attention() {
  const list = waiting();
  return `<section class="panel solo"><div class="ptitle"><span class="lbl">Waits on you</span><span class="box">${list.length}</span></div>
    ${list.length ? `<div class="att"><div class="alist">${list.map((c) => `<button type="button" class="arow ${c.tone}${c.id === ui.at ? ' on' : ''}" data-do="at" data-to="${c.id}"><span class="id mono"><span class="st ${c.tone}">${esc(c.word)}</span> ${c.id}<span class="gap"></span>${ago(c.updated)}</span><b>${esc(c.title)}</b><span class="t2 small">${esc(c.waits.line)}</span></button>`).join('')}</div>${pane(card)}</div>`
    : '<p class="empty">Nothing waits on you.</p>'}</section>`;
}

// ---------- reviews: other people's pull requests ----------

const RCOLS = { Detected: 'Waiting for your review', Assigned: 'Its card is queued or being worked on', 'Ready to post': 'Findings wait for your approval', Held: 'Quiet for two weeks, or still a draft', Posted: 'Your review is on the pull request' };
/** The newest card that reviews this pull request, while it is on the board. */
const cardOf = (r) => state?.cards.findLast((c) => c.reviews === String(r.number) && c.repo === r.repo && c.space === r.space && (c.state !== 'done' || c.reviewed));
/** Where its card stands, in words: a card that nobody started is no review yet. */
const ofCard = (c) => !c || c.state === 'done' ? '' : `${c.id}, ${{ inbox: 'not started', assigned: 'queued', result_ready: 'ready' }[c.state] || 'being reviewed'}`;
function reviewRows() {
  const old = (reviews?.quiet_days || 14) * 864e5;
  return (reviews?.rows || []).map((r) => ({ ...r, key: `${r.repo}-${r.number}`, card: cardOf(r), col: r.answered || cardOf(r)?.reviewed ? 'Posted' : cardOf(r) && cardOf(r).state !== 'inbox' ? (cardOf(r).state === 'result_ready' ? 'Ready to post' : 'Assigned') : r.draft || Date.now() - new Date(r.updated) > old ? 'Held' : 'Detected' }));
}
/** The places the pull requests will take, while they are read for the first time. */
function reviewWait() {
  const ghost = '<div class="tile ghost"><i></i><i></i><i></i></div>';
  return `<p class="waitline" role="status"><span class="spin"></span>Reading pull requests from your code host. This can take a few seconds.</p>
    ${ui.rview === 'list' ? `<div class="rlist" aria-hidden="true">${ghost.repeat(4)}</div>` : `<div class="cols" aria-hidden="true" style="grid-template-columns:repeat(3,minmax(216px,1fr))">${[3, 2, 1].map((n, i) => `<section class="col"><div class="colh"><span class="n">${Object.keys(RCOLS)[i]}</span></div><div class="tiles">${ghost.repeat(n)}</div></section>`).join('')}</div>`}`;
}
function reviewScreen() {
  const q = ui.q.trim().toLowerCase(), rows = reviewRows().filter((r) => !q || `${r.title} ${r.by} ${r.number} ${r.repo}`.toLowerCase().includes(q)), sel = rows.find((r) => r.key === ui.rsel);
  const rtile = (r) => `<button type="button" class="tile${r.key === ui.rsel ? ' open' : ''}" data-do="review" data-to="${esc(r.key)}"><span class="id">#${r.number}<span class="gap"></span>${ago(r.updated)}</span><span class="ti">${esc(r.title)}</span><span class="me">${ui.rview === 'list' ? `<span class="spill">${r.col}</span> ` : ''}${[r.by, r.repo, ofCard(r.card)].filter(Boolean).map(esc).join(' · ')}</span></button>`;
  const order = Object.keys(RCOLS), sorted = [...rows].sort((a, b) => order.indexOf(a.col) - order.indexOf(b.col) || b.updated.localeCompare(a.updated));
  const board = `<div class="cols" data-keep="rcols" style="grid-template-columns:${order.map((c) => rows.some((r) => r.col === c) ? 'minmax(216px,1fr)' : '38px').join(' ')}">${order.map((c) => { const mine = rows.filter((r) => r.col === c); return mine.length ? `<section class="col"><div class="colh"><span class="n">${c}</span><span class="box">${mine.length}</span></div><span class="colx">${RCOLS[c]}</span><div class="tiles" data-keep="r-${c}">${mine.map(rtile).join('')}</div></section>` : `<div class="strip" title="${RCOLS[c]}"><span class="box">0</span><span class="v">${c}</span></div>`; }).join('')}</div>`;
  return `<div class="split first"><section class="panel" aria-label="Reviews"><div class="ptitle"><span class="lbl">Other people's pull requests</span>${reviews ? `<span class="box">${rows.length}</span>` : ''}<span class="gap"></span><button type="button" class="btn sm" data-do="scan" ${reading ? 'disabled' : ''}>${reading ? '<span class="spin"></span>Scanning' : 'Scan now'}</button></div>
    <p class="say">This list is live from your code host. To have one reviewed, file a card of the kind Review with its number. You choose there what is posted.</p>
    <div class="find"><input id="q" class="search" type="search" aria-label="Search reviews" placeholder="Search by title, author or number" value="${esc(ui.q)}">${menu('rview', ui.rview === 'list' ? 'List' : 'Board', [['list', 'List', ui.rview === 'list'], ['board', 'Board', ui.rview === 'board']])}</div>
    ${(reviews?.trouble || []).map((t) => `<p class="say red">${esc(t)}</p>`).join('')}
    ${!reviews ? (reading || !unread ? reviewWait() : `<div class="empty"><p class="red">${esc(unread)}</p><p>The pull requests could not be read.</p><button type="button" class="btn" data-do="scan">Try again</button></div>`) : ui.rview === 'list' ? `<div class="rlist">${sorted.map(rtile).join('') || '<p class="empty">No pull requests ask for your review.</p>'}</div>` : board}</section>
    ${sel ? `<aside class="pane" aria-label="Pull request"><div class="phead"><div class="ptop"><h2>${esc(sel.title)}</h2><button type="button" class="btn sm" data-do="review" data-to="" aria-label="Close">✕</button></div><div class="mono t3 small">${[`#${sel.number}`, sel.repo, sel.col, ofCard(sel.card)].filter(Boolean).map(esc).join(' · ')}</div><div class="line t2">${RCOLS[sel.col]}</div><div class="acts">${sel.card ? btn({ label: `Open ${sel.card.id}`, do: 'go', to: sel.col === 'Ready to post' ? `/card/${sel.card.id}/result` : `/card/${sel.card.id}` }, true) : ''}${btn({ label: 'Open PR', do: 'open', to: sel.url }, !sel.card)}</div></div>
      <div class="sec"><div class="lbl">From</div>${esc(sel.by)}, raised ${when(sel.raised)}, ${sel.comments} comment${sel.comments === 1 ? '' : 's'}</div><div class="sec"><div class="lbl">About it</div><div class="t2 pre">${esc(sel.about || 'No description.')}</div></div></aside>` : ''}</div>`;
}

// ---------- full pages ----------

function page(body, at) {
  if (!card || card.missing || card.peek) { body._page = null; return put(body, `<p class="empty">${esc(card?.missing || 'Loading')}</p>`); }
  const c = card, what = at.tab, got = extra[c.id]?.[what === 'files' ? 'files' : 'pull'];
  const open = (what === 'plan' && c.state === 'plan_ready') || (what === 'result' && c.state === 'result_ready');
  // Redrawn only when the document, the card's state or the theme changes, so a half-read page never jumps.
  const key = JSON.stringify([c.id, what, c[what]?.ref, c.state, c.waits?.line, c.approvals.length, busy.has(c.id), document.documentElement.className, what === 'result' && [c.evidence, c.later, c.remarks], !['plan', 'result'].includes(what) && [got, c.replies]]);
  if (body._page === key) return pins(c, what, open, body);
  document.getElementById('onwords')?.remove();
  const same = body._where === `${c.id}/${what}`, top = scrollY;
  body._page = key; body._where = `${c.id}/${what}`; body._html = null;
  document.title = `${c.id} ${what} · Shipyard`;
  const label = TABS.find(([t]) => t === what)[1];
  body.innerHTML = `<section class="panel solo"><div class="pghead"><div class="pgtop"><a class="btn sm" href="/card/${c.id}" data-link>← ${c.id}</a><span class="rpill">${esc(c.space)}</span><span class="lbl">${label}</span><span class="gap"></span>
      ${c.places.filter((p) => p.pull.number).map(({ repo, pull }) => /^https:/.test(pull.url) ? `<a class="mono small" target="_blank" rel="noopener" href="${esc(pull.url)}">${esc(repo)} · PR #${pull.number} ↗</a>` : `<span class="mono small t3">${c.places.length > 1 ? `${esc(repo)} · ` : ''}PR #${pull.number}</span>`).join(' ')}</div>
      <h1></h1><p class="deck" hidden></p><div class="pills"></div></div>
    <div class="tabs" role="tablist" aria-label="Card pages">${TABS.map(([t, l]) => `<a role="tab" class="tab${t === what ? ' on' : ''}" aria-selected="${t === what}" href="/card/${c.id}/${t}" data-link>${l}</a>`).join('')}</div><div class="two"><div class="read"></div><div class="side"></div></div></section>`;
  $('h1', body).textContent = c.title;
  const main = $('.read', body), side = $('.side', body);
  body._pins = null;
  if (what === 'plan' || what === 'result') { documentPage(c, what, open, body, main, side); pins(c, what, open, body); }
  else if (what === 'files') filesPage(got, main, side);
  else if (!got) main.innerHTML = '<p class="empty">Reading the pull request</p>';
  else if (got.error || !got.pulls.length) main.innerHTML = `<p class="empty">${esc(got.error || 'This card has no pull request yet.')}</p>`;
  else if (what === 'comments') commentsPage(c, got.pulls, main, side);
  else ciPage(got.pulls, main, side);
  if (same) scrollTo(0, top);
}

/** Notes and questions change without drawing the page again, so reading never jumps. */
function pins(c, what, open, body) {
  const got = c.parts[what], key = JSON.stringify([got, open, c.running]);
  if (!got || !c[what] || body._pins === key) return;
  body._pins = key;
  pin(got, { open, running: c.running });
  const n = got.notes.length, many = n ? ` with ${n} note${n === 1 ? '' : 's'}` : '', yes = $(`#call [data-do="approve-${what}"]`), back = $('#call [data-do="send-back-page"]');
  if (yes && what === 'plan') yes.textContent = `Approve plan${many}`;
  if (back) back.textContent = `Send back${many}`;
}

const SEV = { critical: 'r', high: 'r', medium: 'a', low: 'b' };
function findings(c) {
  const rounds = c.evidence.rounds.filter((r) => r.kind === 'full'), all = rounds.flatMap((r) => (r.findings || []).map((f) => ({ ...f, round: r.n, verdict: r.verdicts?.[f.id], answer: r.answers?.[f.id] })));
  if (!rounds.length) return '';
  return `<h3>Adversarial review</h3>${all.length ? all.map((f) => `<div class="finding ${SEV[f.severity] || 'b'}"><div><span class="spill ${SEV[f.severity] || 'b'}">${esc(f.severity)}</span> <span class="mono t3 small">${esc([f.file, f.line].filter(Boolean).join(':'))} · round ${f.round}</span></div><b>${inline(f.claim || f.title || f.summary || '')}</b>
      <p class="t2">${esc(f.verdict ? `Verifier: ${f.verdict.verdict || ''}. ${f.verdict.why || ''}` : 'Not judged by the verifier.')}</p>${f.answer ? `<p class="t2"><b>${esc((f.answer.did || '').replace('_', ' '))}</b> ${esc(f.answer.why || '')}</p>` : ''}</div>`).join('') : `<p>${rounds.length} round${rounds.length === 1 ? '' : 's'} by a fresh reviewer, with no findings.</p>`}`;
}

function documentPage(c, what, open, body, main, side) {
  const raw = c[what];
  if (!raw) { main.innerHTML = `<p class="empty">There is no ${what} yet.</p><span class="doc" data-drawn></span>`; return; }
  const doc = read(raw.text), t = what === 'result' && c.evidence.tests, ran = t && { tone: t.exit ? 'amb' : 'grn', text: `${t.exit ? (t.accepted ? 'Failed, and the session says why that is not this change' : 'Failed') : 'Passed'}: ${(t.runs ? t.tail.join(' · ') : t.tail?.at(-1) || `exit ${t.exit}`).replace(/^=+ | =+$/g, '')}` };
  if (raw.note) withNote(doc, raw.note);
  const { el, toc } = draw(doc, { card: c.id, what, lines: ran ? { tests: ran } : {}, ticked: c.later.steps }), draftKey = `draft:${c.id}:${raw.ref}`;
  if (doc.title) $('h1', body).textContent = doc.title;
  if (doc.deck) { const d = $('.deck', body); d.hidden = false; d.innerHTML = inline(doc.deck); }
  const n = (kind) => doc.choices.filter((x) => x.kind === kind).length, many = (k, w) => k ? `<span class="spill">${k} ${w}${k === 1 ? '' : 's'}</span>` : '';
  const approval = [...c.approvals].reverse().find((a) => a.what === what), settled = approval && (what === 'result' ? ['shipping', 'done'].includes(c.state) : approval.ref === raw.ref);
  $('.pills', body).innerHTML = `${open ? '<span class="spill y">waits on you</span>' : settled ? '<span class="spill g">approved</span>' : ''}${many(n('decision'), 'decision')}${many(n('question'), 'question')}`;
  main.append(el);
  const drafts = keep.get(draftKey, {});
  if (what === 'result' && (c.evidence.tests || c.evidence.rounds.length)) {
    const box = document.createElement('section');
    box.className = 'doc record';
    box.innerHTML = `<h2 id="record"><span class="sn">✓</span><span>The evidence</span></h2><p class="t2">The test run as Shipyard recorded it, and what the reviewer, the verifier and the session each wrote about the findings.</p>
      ${t ? `<div data-tests></div>` : ''}${findings(c)}
      ${c.evidence.files.length ? `<h3>Files</h3><p>${c.evidence.files.map((f) => `<a target="_blank" rel="noopener" href="/api/card/${c.id}/file/${esc(f)}">${esc(f.replace('evidence/', ''))}</a>`).join(' · ')}</p>` : ''}`;
    if (t) {
      const run = fold(`${c.id}/evidence/tests`, 'The recorded test run', ran.text, ran.tone);
      for (const [repo, r] of t.runs ? Object.entries(t.runs) : [['', t]]) run.insertAdjacentHTML('beforeend', `${repo ? `<h4>${esc(repo)}</h4>` : ''}<pre>${esc(r.command)}\n${esc((r.tail || []).join('\n'))}</pre><p>Exit ${r.exit} at commit <code>${esc(r.head.slice(0, 10))}</code>.${r.accepted ? ` The session accepted the failures, because: ${esc(r.accepted)}` : ''}</p>`);
      $('[data-tests]', box).replaceWith(run);
    }
    main.append(box); toc.push(['record', 'The evidence']);
  }
  if (what === 'result' && c.remarks) toc.push(...remarks(c, open, main, drafts, () => keep.set(draftKey, drafts)));
  if (open || doc.choices.length) {
    const call = document.createElement('section');
    call.id = 'call'; call.className = 'call';
    const given = approval?.picks || {}, off = busy.has(c.id) ? 'disabled' : '';
    call.innerHTML = `<h2>${doc.choices.length ? 'Questions and decisions' : 'Your call'}</h2>${choices(doc.choices, { open, given, drafts })}<div id="pinned"></div>
      ${open ? `<label class="lbl" for="words">Anything to add</label><textarea id="words" class="ta" rows="3" placeholder="${what === 'result' && c.remarks ? 'Stays on the card and is not posted.' : 'Optional when you approve.'} To send it back, say what should change.">${esc(drafts._words || '')}</textarea>
      <div class="acts"><button type="button" class="btn pri big" data-do="${what === 'result' && c.remarks ? 'post-review' : `approve-${what}`}" ${off}>${what === 'result' && c.remarks ? '' : `Approve ${what}`}</button><button type="button" class="btn big" data-do="send-back-page" ${off}>Send back</button></div><p class="t2 small does">${what === 'result' && c.remarks ? '' : 'Approve: '}${esc(c.does[what])}</p>` : settled ? `<p class="t2">${receipt(c, what).at(-1)}.</p>` : ''}`;
    main.append(call); toc.push(['call', doc.choices.length ? 'Questions and decisions' : 'Your call']);
    call.addEventListener('input', (e) => {
      if (e.target.dataset.pick) { drafts[e.target.dataset.pick] = e.target.value; for (const o of $$('.opt', e.target.closest('.opts'))) o.classList.toggle('pick', $('input', o).checked); }
      if (e.target.dataset.answer) drafts[e.target.dataset.answer] = e.target.value;
      if (e.target.id === 'words') drafts._words = e.target.value;
      keep.set(draftKey, drafts);
    });
  }
  if (open && what === 'result' && c.remarks) sayPost(c, main);
  split(el, $('#call', main), open);
  if ($('.fold3', main)) main.insertAdjacentHTML('afterbegin', '<button type="button" class="btn sm foldall" data-do="folds">Open every part</button>');
  const got = receipt(c, what), sent = c.sent_back.filter((b) => b.what === what);
  side.innerHTML = `${open ? '<div class="bx"><div class="lbl">Your call</div><p class="t2">Read it through, or go straight to the end. Select any words, or press + beside a part, to leave a note or ask a question.</p><a class="btn" href="#call">Go to the decision</a></div>' : ''}
    ${toc.length > 2 ? `<nav class="bx toc" aria-label="On this page"><div class="lbl">On this page</div>${toc.map(([id, t]) => `<a href="#${id}">${esc(t)}</a>`).join('')}</nav>` : ''}
    ${got.length || sent.length ? `<div class="bx"><div class="lbl">Receipt</div>${sent.map((b) => `<p class="t2 pre">${esc(name(b.by))} sent it back on ${when(b.at)}: "${esc(b.said)}"</p>`).join('')}${got.map((g) => `<p class="t2">${g}</p>`).join('')}</div>` : ''}`;
}

/** A review's comments for the pull request: each kept, edited or dropped here, then posted with one press. */
function remarks(c, open, main, drafts, save) {
  const r = c.remarks, box = document.createElement('section'), fresh = { of: r.ref, keep: {}, text: {}, verdict: '' }, mine = drafts._remarks = drafts._remarks?.of === r.ref ? drafts._remarks : fresh;
  const keeps = (x) => mine.keep[x.id] ?? x.keep, says = (x) => mine.text[x.id] ?? x.now, verdict = mine.verdict || r.chosen || 'comment';
  const where = (x) => x.file ? `${x.file}${x.line ? `:${x.line}` : ''}` : 'the whole pull request', closed = c.state === 'done';
  const names = { comment: ['Comment only', 'Your comments, and no verdict'], changes: ['Request changes', 'It shows as blocked by you until you approve'], approve: ['Approve', 'It shows as approved by you'] };
  box.className = 'doc record'; box.id = 'remarks';
  box.innerHTML = `<h2><span class="sn">✎</span><span>Comments for pull request #${esc(r.number)}</span></h2>
    <p class="t2">${open ? 'Untick what should not be posted, and change the words as you like. They go out under your name, and only when you press the button below.' : closed ? 'What was posted, and what was not.' : 'Drafted by the session. Nothing is posted yet.'}</p>
    ${r.comments.map((x) => `<div class="finding remark ${SEV[x.severity]}${open && !x.posted && !keeps(x) ? ' off' : ''}"><div><span class="spill ${SEV[x.severity]}">${esc(x.severity)}</span> <span class="mono t3 small">${esc(where(x))}</span>${x.posted ? ' <span class="spill g">posted</span>' : closed ? ' <span class="spill">not posted</span>' : ''}</div>
      ${open && !x.posted ? `<label class="drop"><input type="checkbox" data-keep-remark="${esc(x.id)}" ${keeps(x) ? 'checked' : ''}> Post this</label><textarea class="ta" rows="3" data-remark="${esc(x.id)}" aria-label="Comment ${esc(x.id)}, on ${esc(where(x))}">${esc(says(x))}</textarea>${x.file && !x.inline ? '<p class="t3 small">This line is not part of the change, so it goes on the pull request as a whole and names the line.</p>' : ''}` : `<p class="pre">${esc(x.now)}</p>`}</div>`).join('') || '<p>The session found nothing to comment on.</p>'}
    ${open ? `<fieldset class="choice"><legend>Your verdict</legend><div class="opts">${Object.entries(names).map(([v, [label, means]]) => `<label class="opt${v === verdict ? ' pick' : ''}"><span class="oh"><input type="radio" name="verdict" value="${v}" ${v === verdict ? 'checked' : ''}><b>${label}</b></span>${v === r.verdict ? '<span class="spill c">the session suggests this</span>' : ''}<span class="od">${means}</span></label>`).join('')}</div>${r.because ? `<p class="t2"><b>Why it suggests that:</b> ${inline(r.because)}</p>` : ''}</fieldset>` : ''}`;
  box.addEventListener('input', (e) => {
    const { keepRemark, remark } = e.target.dataset;
    if (keepRemark) { mine.keep[keepRemark] = e.target.checked; e.target.closest('.remark').classList.toggle('off', !e.target.checked); }
    if (remark) mine.text[remark] = e.target.value;
    if (e.target.name === 'verdict') { mine.verdict = e.target.value; for (const o of $$('.opt', box)) o.classList.toggle('pick', $('input', o).checked); }
    save(); sayPost(c, main);
  });
  main.append(box);
  return [['remarks', 'Comments to post']];
}
const keptRemarks = () => $$('[data-keep-remark]:checked').map((b) => ({ id: b.dataset.keepRemark, text: $(`[data-remark="${b.dataset.keepRemark}"]`).value.trim() })).filter((k) => k.text);
const theVerdict = () => $('[name=verdict]:checked')?.value || 'comment';
/** The button says exactly what it will do. */
function sayPost(c, at = document) {
  const b = $('[data-do="post-review"]', at), n = $$('[data-keep-remark]:checked', at).filter((x) => $(`[data-remark="${x.dataset.keepRemark}"]`, at).value.trim()).length;
  const v = $('[name=verdict]:checked', at)?.value, act = { changes: 'request changes', approve: 'approve' }[v], on = ` #${c.remarks.number}`;
  if (b) b.textContent = n ? `Post ${n} comment${n === 1 ? '' : 's'} on${on}${act ? ` and ${act}` : ''}` : act ? `${act[0].toUpperCase()}${act.slice(1)}${v === 'changes' ? ' on' : ''}${on}` : 'Finish without posting';
}

/** What was chosen on the open page: every decision by name, and every question answered. */
function chosen() {
  const picks = {};
  for (const i of $$('[data-pick]:checked')) picks[i.dataset.pick] = i.value;
  for (const t of $$('[data-answer]')) if (t.value.trim()) picks[t.dataset.answer] = t.value.trim();
  return picks;
}

function filesPage(got, main, side) {
  if (!got || got.error) { main.innerHTML = `<p class="empty">${esc(got?.error || 'Reading the change')}</p>`; return; }
  main.classList.add('full'); side.remove();
  const sum = (k) => got.files.reduce((t, f) => t + f[k], 0);
  main.innerHTML = got.files.length ? `<p class="t2">${got.files.length} file${got.files.length === 1 ? '' : 's'} · <span class="grn">+${sum('added')}</span> <span class="red">−${sum('removed')}</span></p>${got.files.map((f) => `<details class="file" ${got.files.length < 9 ? 'open' : ''}><summary><span class="mono">${esc(f.path)}</span><span class="grn mono">+${f.added}</span><span class="red mono">−${f.removed}</span></summary><pre class="diff">${f.lines.map((l) => `<span class="${l[0] === '+' ? 'add' : l[0] === '-' ? 'del' : l.startsWith('@@') ? 'hunk' : ''}">${esc(l) || ' '}</span>`).join('')}${f.cut ? '<span class="hunk">The rest is too long to show here.</span>' : ''}</pre></details>`).join('')}` : '<p class="empty">No change yet.</p>';
}

const inRepo = (pulls, pr) => pulls.length > 1 ? `<h3>${esc(pr.repo)} · #${pr.number}${pr.state === 'open' ? '' : ` · ${esc(pr.state)}`}</h3>` : '';
const replyKey = (r) => `${r.repo || ''}|${r.comment}`;
function commentsPage(c, pulls, main, side) {
  main.innerHTML = pulls.map((pr) => inRepo(pulls, pr) + comments(c, pr)).join('');
  const said = (pr) => { const who = (state) => pr.reviews.filter((r) => r.state === state).map((r) => r.by), oks = who('approved'), asks = who('changes_requested'); return `<p class="t2">${pulls.length > 1 ? `<b>${esc(pr.repo)}:</b> ` : ''}${oks.length ? `Approved by ${esc(oks.join(', '))}. ` : ''}${asks.length ? `Changes asked by ${esc(asks.join(', '))}.` : ''}${!oks.length && !asks.length ? 'No one has approved or asked for changes yet.' : ''}</p>`; };
  side.innerHTML = `${c.waits && c.state === 'shipping' ? `<div class="bx"><div class="lbl">Ship</div><p class="t2">${esc(c.waits.line)}</p><button type="button" class="btn pri big" data-do="ship" ${busy.has(c.id) ? 'disabled' : ''}>Ship</button><p class="t3 small">Dropped replies are not sent.</p></div>` : ''}
    <div class="bx"><div class="lbl">Reviewers</div>${pulls.map(said).join('')}</div><button type="button" class="btn" data-do="reread">Read it again</button>`;
}
function comments(c, pr) {
  const drafted = c.replies.filter((r) => !r.repo || r.repo === pr.repo), draft = new Map(drafted.map((r) => [r.comment, r])), sent = new Map(pr.sent.map((r) => [r.comment, r]));
  const orphans = drafted.filter((r) => !pr.comments.some((x) => x.id === r.comment));
  const item = (id, by, where, text) => { const d = draft.get(id), s = sent.get(id); return `<div class="item"><div class="mono t3 small">${esc(by)}${where ? ` on ${esc(where)}` : ''} ${d ? '<span class="spill y">reply drafted</span>' : s ? '<span class="spill g">answered</span>' : ''}</div><blockquote class="pre">${esc(text)}</blockquote>
    ${d ? `<label class="lbl" for="r${esc(replyKey(d))}">Drafted reply</label><textarea id="r${esc(replyKey(d))}" class="ta" rows="3" data-reply="${esc(replyKey(d))}">${esc(d.text)}</textarea><label class="drop"><input type="checkbox" data-drop="${esc(replyKey(d))}"> Drop this reply</label>` : s ? `<p class="t2"><b>You replied:</b> ${esc(s.text)}</p>` : ''}</div>`; };
  return [...pr.comments].reverse().map((x) => item(x.id, x.by, x.path && `${x.path}${x.line ? `:${x.line}` : ''}`, x.text)).join('') + orphans.map((r) => item(r.comment, 'A comment that is no longer open', '', '')).join('') || '<p class="empty">No open comments from other people.</p>';
}

function ciPage(pulls, main, side) {
  main.innerHTML = pulls.map((pr) => inRepo(pulls, pr) + checks(pr)).join('');
  side.innerHTML = '<button type="button" class="btn" data-do="reread">Read it again</button>';
}
function checks(pr) {
  const tone = { passed: 'g', failed: 'r', running: 'c' }[pr.ci.state] || '', words = { passed: 'All checks passed on the last push.', failed: 'A check failed on the last push.', running: 'Checks are running on the last push.', none: 'No checks have run on the last push.' }[pr.ci.state];
  return `<div class="item"><span class="spill ${tone}">${esc(pr.ci.state === 'none' ? 'not run' : pr.ci.state)}</span><p>${words}</p>${pr.ci.name ? `<p>${/^https:/.test(pr.ci.url || '') ? `<a target="_blank" rel="noopener noreferrer" href="${esc(pr.ci.url)}">${esc(pr.ci.name)} ↗</a>` : esc(pr.ci.name)}</p>` : ''}<p class="mono t3 small">commit ${esc((pr.head || '').slice(0, 10))} · ${esc(pr.state)}${pr.draft ? ', draft' : ''}</p></div>`;
}

// ---------- doing things ----------

async function run(id, action, body, says) {
  if (busy.has(id)) return;
  busy.add(id); ui.menu = null;
  toast(says.wait, '', true); paint();
  try { const got = await post(`/api/card/${id}/${action}`, body); toast(got.said?.join(' ') || says.done); delete extra[id]; } catch (e) { toast(e.message, 'red'); }
  busy.delete(id); $('#body')._page = null;
  await refresh();
}

/** A small form in a dialog. Resolves with its values, or null when cancelled. */
function ask({ title, text, fields, yes }) {
  const box = $('#ask');
  box.innerHTML = `<form method="dialog"><h2>${esc(title)}</h2>${text ? `<p class="t2">${esc(text)}</p>` : ''}${fields}<div class="acts"><button class="btn pri" value="yes">${esc(yes)}</button><button class="btn" value="no" formnovalidate>Cancel</button></div></form>`;
  box.returnValue = 'no'; box.showModal(); $('textarea,input,select', box)?.focus();
  return new Promise((done) => { box.onclose = () => done(box.returnValue === 'yes' ? Object.fromEntries([...new FormData($('form', box))]) : null); });
}
const words = (hint) => `<textarea class="ta" name="words" rows="5" required aria-label="${esc(hint)}" placeholder="${esc(hint)}"></textarea>`;

const DO = {
  go: (to) => go(to),
  card: (to) => go(here().id === to && here().screen === 'cards' ? '/' : `/card/${to}`),
  open: (to) => { if (/^https:\/\//.test(to)) window.open(to, '_blank', 'noopener'); },
  at: (to) => { ui.at = to; ui.menu = null; open(); },
  review: (to) => { ui.rsel = ui.rsel === to ? null : to; paint(); },
  type: (to) => { ui.types = ui.types.includes(to) ? ui.types.filter((t) => t !== to) : [...ui.types, to]; keep.set('types', ui.types); paint(); },
  theme: () => { const root = document.documentElement, light = !root.classList.contains('light'); root.classList.toggle('light', light); root.classList.toggle('dark', !light); localStorage.setItem('theme', light ? 'light' : 'dark'); paint(); },
  menu: (to) => { ui.menu = ui.menu === to ? null : to; paint(); },
  choose: (to) => { const [k, v] = to.split(/=(.*)/s); ui[k] = v; if (k === 'view' || k === 'rview') keep.set(k, v); ui.menu = null; paint(); },
  done: () => { ui.done = !ui.done; paint(); },
  folds: () => {
    const all = $$('.read .fold3, .read .fold2'), open = all.some((d) => !d.open);
    for (const d of all) d.open = open;
    $('.foldall').textContent = open ? 'Close the parts' : 'Open every part';
  },
  scan: async () => {
    if (reading) return;
    const had = !!reviews, done = readReviews(true);
    paint();
    const ok = await done;
    if (!had && here().screen === 'reviews') return; // the page itself says how it went
    toast(ok ? 'Reviews are up to date' : `Reviews could not be read: ${unread}`, ok ? '' : 'red');
  },
  reread: () => { delete extra[card.id]; refresh(); },
  copy: async (to) => { await navigator.clipboard.writeText(to); ui.menu = null; toast('Copied'); paint(); },
  start: () => run(card.id, 'start', {}, { wait: 'Starting it', done: 'Started' }),
  resume: () => run(card.id, 'resume', {}, { wait: 'Waking the session', done: 'It carries on' }),
  check: () => run(card.id, 'check', {}, { wait: 'Reading the pull request', done: 'Checked' }),
  'approve-plan': () => run(card.id, 'approve-plan', { ref: card.plan.ref, picks: here().screen === 'page' ? chosen() : {}, words: $('#words')?.value || '' }, { wait: 'Approving', done: 'Plan approved. The session starts building' }),
  'approve-result': () => run(card.id, 'approve-result', { ref: card.result.ref, words: $('#words')?.value || '' }, { wait: 'Approving, then publishing', done: 'Result approved' }),
  'post-review': async () => {
    const id = card.id, n = card.remarks.number, body = { ref: card.result.ref, comments: card.remarks.ref, kept: keptRemarks(), verdict: theVerdict(), words: $('#words')?.value || '' };
    let at;
    if (body.kept.length || body.verdict !== 'comment') {
      toast('Reading the pull request', '', true);
      try { at = await get(`/api/card/${id}/target`); } catch (e) { return toast(e.message, 'red'); }
      toast('');
      if (at.moved) {
        const sure = await ask({ title: `#${n} changed since this review`, text: 'It has new commits that the session did not read. A comment may sit on a line that moved, or be about something already fixed. To have it read again, cancel and send the review back.', fields: '', yes: 'Post anyway' });
        if (!sure) return;
      }
    }
    run(id, 'post-review', { ...body, seen: at?.head }, { wait: body.kept.length ? 'Posting' : 'Saving', done: body.kept.length || body.verdict !== 'comment' ? `Posted on #${n}` : 'Done. Nothing was posted' });
  },
  'send-back-page': () => {
    const said = $('#words').value.trim(), picks = Object.entries(chosen());
    if (!said && !card.parts[here().tab].notes.length) { toast('Say what should change, then send it back', 'red'); $('#words').focus(); return; }
    run(card.id, 'send-back', { words: (said || 'My notes are on the parts.') + (picks.length ? `\n\nMy picks so far:\n${picks.map(([k, v]) => `- ${k} = ${v}`).join('\n')}` : '') }, { wait: 'Sending it back', done: 'Sent back. The session is on it' });
  },
  'send-back': async () => { const id = card.id, got = await ask({ title: 'Send it back', fields: words('What should change?'), yes: 'Send back' }); if (got) run(id, 'send-back', got, { wait: 'Sending it back', done: 'Sent back. The session is on it' }); },
  edit: async () => {
    const id = card.id;
    ui.menu = null;
    let now;
    try { now = await get(`/api/card/${id}/edit`); } catch (e) { return toast(e.message, 'red'); }
    if ($('#ask').open) return;
    form = editCard(id, state, now, { fit: (space) => get(`/api/card/${id}/edit${space ? `/${encodeURIComponent(space)}` : ''}`), save: (body) => post(`/api/card/${id}/edit`, body) });
    const said = await form.done;
    form = null;
    if (said) toast(said.join(' ') || 'Saved');
    refresh();
  },
  rename: async () => { const id = card.id, got = await ask({ title: 'Change the title', text: 'Only the label changes. The branch, story and pull request keep their old names.', fields: `<input class="search" name="title" required aria-label="Title" value="${esc(card.title)}">`, yes: 'Save' }); if (got) run(id, 'edit', { fields: { title: got.title } }, { wait: 'Saving', done: 'Saved' }); },
  reask: async () => {
    const id = card.id, waits = card.state === 'plan_ready', now = card.ask;
    const got = await ask({ title: 'Change the request', text: `${waits ? 'The plan that waits for you is sent back. ' : ''}The session plans again from the new words. A plan for the old ones is not taken.`, fields: `<textarea class="ta" name="ask" rows="8" required aria-label="What should get done?">${esc(now)}</textarea>`, yes: waits ? 'Save and send back' : 'Save' });
    if (got && got.ask.trim() !== now.trim()) run(id, 'edit', { fields: { ask: got.ask } }, { wait: 'Saving', done: 'Saved' });
  },
  'plan-switch': () => run(card.id, 'edit', { fields: { autonomy: card.attended ? 'autonomous' : 'attended' } }, { wait: 'Saving', done: 'Saved' }),
  tell: async () => { const id = card.id, asked = card.waits?.kind === 'question', got = await ask({ title: asked ? 'Answer' : 'Message the session', text: asked ? card.waits.line : '', fields: words('Your message'), yes: 'Send' }); if (got) run(id, 'tell', got, { wait: 'Sending', done: 'Sent' }); },
  part: (to) => onPart(document.getElementById(to), ''),
  'part-drop': (to) => partly('part-drop', { what: here().tab, n: Number(to) }, 'Removed'),
  note: async () => { const id = card.id, got = await ask({ title: 'Add a note', fields: words('A line for the card. The session is not woken.'), yes: 'Add' }); if (got) run(id, 'note', got, { wait: 'Adding', done: 'Added' }); },
  move: async (key) => { const id = card.id, m = card.moves.find((x) => x.key === key), got = await ask({ title: `${m.label}?`, text: m.does, fields: '', yes: m.label }); if (got) run(id, 'move', { key }, { wait: 'Sending', done: 'Done. See the card\'s events for the result' }); },
  close: async () => { const id = card.id, got = await ask({ title: `Close ${id} without ${todo(card) ? 'doing' : 'shipping'} it?`, text: todo(card) ? '' : 'Its session stops. Its branch and pull request stay as they are, and its worktree stays for a week.', fields: words('Why?'), yes: 'Close the card' }); if (got) run(id, 'close', got, { wait: 'Closing', done: 'Closed' }); },
  tick: (key) => { const done = !card.later.steps.find((s) => s.key === key)?.done; run(card.id, 'later-tick', { key, done }, { wait: 'Saving', done: done ? 'Ticked' : 'Not done after all' }); },
  follow: (to) => run(card.id, 'later-answer', { follow: to === 'yes' }, { wait: 'Saving', done: to === 'yes' ? 'It stays here until the steps are ticked' : 'No follow-up' }),
  finish: () => run(card.id, 'close', { words: 'done' }, { wait: 'Marking it done', done: 'Done' }),
  ship: () => {
    const body = { drafted: card.replies, replies: card.replies.map((r) => ({ ...(r.repo && { repo: r.repo }), comment: r.comment, text: $(`[data-drop="${replyKey(r)}"]`)?.checked ? '' : $(`[data-reply="${replyKey(r)}"]`)?.value ?? r.text })) };
    run(card.id, 'ship', body, { wait: 'Sending', done: 'Shipped' });
  },
  new: async () => {
    const body = await newCard(state);
    if (!body) return;
    try { const made = await post('/api/file', body); toast(`Filed ${made.id}`); go(`/card/${made.id}`); } catch (e) { toast(e.message, 'red'); }
  },
};

/** One change to a note or question. The page stays as it is; only the pins are drawn again. */
async function partly(action, body, says) {
  try { await post(`/api/card/${card.id}/${action}`, body); toast(says); } catch (e) { toast(e.message, 'red'); return false; }
  await refresh();
  return true;
}
async function onPart(el, quote, words = '', kind = 'note') {
  const what = here().tab, ref = card[what].ref, { section, near } = el.dataset;
  const got = await ask({ title: 'On this part', yes: 'Add', fields: `<blockquote class="pq">${quote ? `“${esc(quote)}”` : esc(near)}</blockquote>
    <textarea class="ta" name="words" rows="4" required aria-label="Your note or question" placeholder="What should change, or what do you want to know?">${esc(words)}</textarea>
    <label class="check"><input type="radio" name="kind" value="note" ${kind === 'note' ? 'checked' : ''}><span><b>Note.</b> It waits here and goes when you send the ${what} back${what === 'plan' ? ' or approve it' : ''}.</span></label>
    <label class="check"><input type="radio" name="kind" value="ask" ${kind === 'ask' ? 'checked' : ''}><span><b>Ask now.</b> The session answers here. The ${what} stays as it is.</span></label>` });
  if (!got) return;
  const sent = await partly(got.kind === 'ask' ? 'part-ask' : 'part-note', { what, ref, section, near, quote, words: got.words }, got.kind === 'ask' ? 'Asked. The answer will show here' : 'Noted');
  if (!sent && el.isConnected) onPart(el, quote, got.words, got.kind);
}
selecting(onPart);

document.addEventListener('toggle', (e) => { const key = e.target.dataset?.fold; if (key) opened[e.target.open ? 'add' : 'delete'](key); }, true);
document.addEventListener('click', (e) => {
  const spot = e.target.closest('a[href^="#"]');
  if (spot) { const d = document.getElementById(spot.getAttribute('href').slice(1))?.closest('.fold3'); if (d) d.open = true; }
  const link = e.target.closest('a[data-link]');
  if (link && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.button) { e.preventDefault(); return go(link.getAttribute('href')); }
  const b = e.target.closest('[data-do]');
  if (b) { e.stopPropagation(); return DO[b.dataset.do]?.(b.dataset.to || ''); }
  if (ui.menu) { ui.menu = null; paint(); }
});
document.addEventListener('input', (e) => { if (e.target.id === 'q') { ui.q = e.target.value; paint(); if (here().screen === 'cards' && ui.q.trim() && state) load('archive').then(paint, () => {}); } });
document.addEventListener('keydown', (e) => {
  if (e.key !== 'Escape' || $('#ask').open) return;
  if (ui.menu) { ui.menu = null; paint(); } else if (here().id && ['cards', 'archive'].includes(here().screen)) go(here().screen === 'cards' ? '/' : '/archive');
});
addEventListener('popstate', () => { ui.menu = null; open(); });
refresh();
setInterval(() => { if (!document.hidden) refresh(); }, 4000);
document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
