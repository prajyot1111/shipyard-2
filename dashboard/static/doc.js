// plan.md and result.md as a page: prose, real figures, and the decisions gathered at the bottom.
import { marked } from './vendor/marked.esm.js';
import { esc, inline, figure, isFigure } from './figures.js';

const $ = (s, at) => at.querySelector(s);
const fileUrl = (card, path) => `/api/card/${card}/file/${path.split('/').map(encodeURIComponent).join('/')}`;

function renderer(card) {
  return {
    html: ({ text }) => esc(text), // a card's words are never markup
    link({ href, title, tokens }) {
      const words = this.parser.parseInline(tokens);
      if (/^(evidence|reviews)\//.test(href)) return `<a href="${esc(fileUrl(card, href))}" target="_blank" rel="noopener">${words}</a>`;
      if (!/^https?:\/\//.test(href)) return words;
      return `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer"${title ? ` title="${esc(title)}"` : ''}>${words}</a>`;
    },
    image({ href, text }) {
      if (!/^(evidence|reviews)\//.test(href)) return esc(text || href);
      return `<a class="shot" href="${esc(fileUrl(card, href))}" target="_blank" rel="noopener"><img loading="lazy" src="${esc(fileUrl(card, href))}" alt="${esc(text)}"><span>${esc(text)}</span></a>`;
    },
  };
}

// decision: q, options with gains and costs, a pick and why. question: q and a suggested answer.
function readChoice(kind, key, text) {
  const out = { kind, key, q: '', options: [], pick: '', because: '', suggest: '' };
  for (const line of text.split('\n')) {
    const m = line.match(/^\s*(q|pick|because|suggest|option\s+(\S+?))\s*:\s*(.*)$/);
    if (!m) continue;
    if (m[2]) { const [name, gains, costs] = m[3].split('|').map((s) => s.trim()); out.options.push({ id: m[2], name, gains, costs }); } else out[m[1]] = m[3].trim();
  }
  if (!out.q || (kind === 'decision' && out.options.length < 2)) console.error(`${kind} ${key}: it needs q${kind === 'decision' ? ' and two options' : ''}`);
  return out;
}

export function read(text) {
  const tokens = marked.lexer(text), choices = [], body = [];
  let title = '', deck = '';
  for (const t of tokens) {
    if (t.type === 'space') continue;
    if (t.type === 'heading' && t.depth === 1 && !title) { title = t.text; continue; }
    const [kind, ...rest] = t.type === 'code' ? (t.lang || '').trim().split(/\s+/) : [''];
    if (kind === 'decision' || kind === 'question') { choices.push(readChoice(kind, rest[0] || `${kind}-${choices.length + 1}`, t.text)); continue; }
    if (title && !deck && !body.length && t.type === 'paragraph') { deck = t.text; continue; }
    body.push({ t, kind, name: rest.join(' ') });
  }
  // A heading left with nothing under it held only decisions, which are at the bottom now.
  const kept = body.filter((b, i) => b.t.type !== 'heading' || (body[i + 1] && !(body[i + 1].t.type === 'heading' && body[i + 1].t.depth <= b.t.depth)));
  return { title, deck, choices, body: kept };
}

/** A design note from its own file, as the "How it works" section of a result that has none. Its words stay as they are. */
export function withNote(doc, text) {
  const after = /^(how to test it|tests|review|after this ships|not verified|what i did not check|risk|pull request(:.*)?)$/i;
  const at = doc.body.findIndex((b) => b.t.type === 'heading' && b.t.depth === 2 && after.test(b.t.text));
  const note = marked.lexer(text).filter((t) => t.type !== 'space').map((t) => {
    const kind = t.type === 'code' ? (t.lang || '').trim().split(/\s+/)[0] : '';
    return { t: t.type === 'heading' ? { ...t, depth: Math.max(3, t.depth + 1) } : t, kind: isFigure(kind) ? kind : '', name: isFigure(kind) ? t.lang.trim().split(/\s+/).slice(1).join(' ') : '' };
  });
  doc.body.splice(at < 0 ? doc.body.length : at, 0, { t: { type: 'heading', depth: 2, text: 'How it works' }, kind: '', name: '' }, ...note);
  return doc;
}

const FOLDED = /^(how it works|how to test it|tests)$/i, LATER = /^after this ships$/i, WAITS = /^waits for:\s*/i;
export const opened = new Set(); // the folds a person opened, so a page that is drawn again keeps them
const still = () => new URLSearchParams(location.search).has('still'); // a picture of the page shows everything

/** One part that opens: its title, and a line saying what is inside. */
export function fold(key, title, line = '', tone = '', number = '') {
  const el = document.createElement('details');
  el.className = 'fold3'; el.dataset.fold = key; el.open = still() || opened.has(key);
  el.innerHTML = `<summary>${number ? `<span class="sn">${number}</span>` : ''}<span class="ft"><b>${marked.parseInline(title)}</b><span class="fl ${tone}">${inline(line)}</span></span></summary>`;
  return el;
}

const written = new Map();
/** A few lines of a card's own markdown, as html. */
export function prose(text, card) {
  const key = `${card}\n${text}`;
  if (!written.has(key)) { marked.use({ renderer: renderer(card), gfm: true }); written.set(key, marked.parse(text)); }
  return written.get(key);
}

export function draw(doc, { card, what, lines = {}, ticked = [] }) {
  marked.use({ renderer: renderer(card), gfm: true });
  const out = document.createElement('article');
  out.className = 'doc';
  const jobs = [], toc = [];
  let section = 0, fig = 0, frame = 0, into = out, later = false;
  doc.body.forEach(({ t, kind, name }, i) => {
    if (later && t.type === 'heading' && t.depth === 3) {
      const next = doc.body[i + 1]?.t, waits = next?.type === 'paragraph' && WAITS.test(next.text) ? next.text : '';
      const when = ticked.find((s) => s.title === t.text && s.done);
      into = fold(`${card}/${what}/later/${t.text}`, t.text, when ? 'Done' : waits, when ? 'grn' : '');
      return out.append(into);
    }
    if (later && into !== out && t.type === 'paragraph' && WAITS.test(t.text)) return; // it is the fold's line
    if (t.type === 'heading' && t.depth === 2) {
      into = out;
      later = what === 'result' && LATER.test(t.text);
      const folded = t.text.match(/^pull request(?:: *(.+))?$/i);
      const el = document.createElement(folded ? 'details' : 'h2');
      if (folded) {
        el.className = 'fold2';
        el.innerHTML = `<summary>The text on the pull request${folded[1] ? ` in ${esc(folded[1])}` : ''}</summary>`;
        out.append(el); into = el;
        el.open = still();
        return;
      }
      section += 1;
      if (what === 'result' && FOLDED.test(t.text)) {
        const said = lines[t.text.toLowerCase()];
        into = fold(`${card}/${what}/${t.text}`, t.text, said?.text, said?.tone, String(section).padStart(2, '0'));
        into.id = `s${section}`;
        toc.push([into.id, t.text]);
        return out.append(into);
      }
      el.id = `s${section}`;
      el.innerHTML = `<span class="sn">${String(section).padStart(2, '0')}</span><span>${marked.parseInline(t.text)}</span>`;
      toc.push([el.id, t.text.replace(/[`*]/g, '')]);
      out.append(el);
    } else if (isFigure(kind)) {
      if (kind !== 'summary') fig += 1;
      into.append(figure(kind, name, t.text, fig));
    } else if (kind === 'copy') {
      const el = document.createElement('figure');
      el.className = 'fig copybox';
      el.innerHTML = `<div class="fighead"><span class="lbl">To paste</span><b>${inline(name)}</b><span class="ctl2"><button type="button" class="btn sm" data-do="copy">Copy</button></span></div><pre tabindex="0">${esc(t.text)}</pre>`;
      $('button', el).dataset.to = t.text;
      into.append(el);
    } else if (kind === 'mermaid') {
      const el = document.createElement('figure');
      fig += 1;
      el.className = 'fig';
      el.innerHTML = `<figcaption class="fighead"><span class="lbl">Figure ${fig}</span><b>${inline(name)}</b></figcaption><div class="canvas mer"></div>`;
      into.append(el);
      jobs.push(mermaid(el.querySelector('.mer'), t.text));
    } else if (kind === 'html') {
      const el = document.createElement('figure');
      fig += 1;
      el.className = 'fig';
      el.innerHTML = `<figcaption class="fighead"><span class="lbl">Figure ${fig}</span><b>${inline(name)}</b></figcaption><iframe sandbox="allow-scripts" title="${esc(name)}" src="/api/card/${card}/frame/${what}/${frame++}${document.documentElement.classList.contains('light') ? '' : '#dark'}"></iframe>`;
      into.append(el);
    } else {
      const el = document.createElement('div');
      el.className = 'prose';
      el.innerHTML = marked.parser([t]);
      for (const table of el.querySelectorAll('table')) { const box = document.createElement('div'); box.className = 'tbl'; table.replaceWith(box); box.append(table); }
      into.append(...el.childNodes);
    }
  });
  for (const el of out.querySelectorAll('.fold3')) { // no line of its own: how it begins
    const line = $('.fl', el), first = line.textContent ? '' : $(':scope > p, :scope > ul > li, :scope > ol > li', el)?.textContent.trim() || '';
    if (first) line.textContent = first.length > 110 ? `${first.slice(0, 107).replace(/\s+\S*$/, '')}...` : first;
  }
  Promise.all(jobs).finally(() => { out.dataset.drawn = '1'; });
  return { el: out, toc };
}

addEventListener('message', (e) => {
  const height = Number(e.data?.frameHeight);
  if (!height) return;
  for (const f of document.querySelectorAll('.fig iframe')) if (f.contentWindow === e.source) f.style.height = `${Math.min(height + 4, 1600)}px`;
});

let loading = null, count = 0;
async function mermaid(host, text) {
  loading ??= new Promise((ok, bad) => { const s = document.createElement('script'); s.src = '/static/vendor/mermaid.min.js'; s.onload = ok; s.onerror = bad; document.head.append(s); });
  try {
    await loading;
    const css = getComputedStyle(document.documentElement), v = (n) => css.getPropertyValue(n).trim();
    window.mermaid.initialize({
      startOnLoad: false, securityLevel: 'strict', theme: 'base', fontFamily: css.getPropertyValue('--sans'),
      themeVariables: { background: v('--bg'), primaryColor: v('--s2'), primaryTextColor: v('--t1'), primaryBorderColor: v('--h2'), lineColor: v('--t3'), secondaryColor: v('--s3'), tertiaryColor: v('--s1'), edgeLabelBackground: v('--bg'), noteBkgColor: v('--ambs'), noteTextColor: v('--t1'), noteBorderColor: v('--amb'), fontSize: '13px' },
    });
    const { svg } = await window.mermaid.render(`mer${++count}`, text);
    host.innerHTML = svg;
  } catch (error) {
    console.error(`mermaid: ${error.message || error}`);
    host.innerHTML = `<p><b>This diagram could not be drawn.</b></p><pre>${esc(text)}</pre>`;
  }
}

// The decisions and questions, together. `given` marks what was chosen once it is settled.
export function choices(list, { open, given, drafts }) {
  const nth = {};
  return list.map((c) => {
    const i = (nth[c.kind] = (nth[c.kind] ?? -1) + 1);
    const mine = open ? drafts[c.key] : given[c.key];
    if (c.kind === 'question') {
      return `<fieldset class="choice"><legend><span class="lbl">Question ${i + 1}</span>${inline(c.q)}</legend>
        ${c.suggest ? `<p class="t2">The plan assumes: ${inline(c.suggest)}</p>` : ''}
        ${open ? `<textarea class="ta" rows="2" data-answer="${esc(c.key)}" aria-label="${esc(c.q)}" placeholder="Leave empty to go with that">${esc(mine || '')}</textarea>` : `<p><b>${mine ? inline(mine) : 'Went with the plan'}</b></p>`}</fieldset>`;
    }
    const picked = mine ? mine.split(':')[0] : c.pick;
    return `<fieldset class="choice"><legend><span class="lbl">Decision ${i + 1}</span>${inline(c.q)}</legend><div class="opts">
      ${c.options.map((o) => `<label class="opt${o.id === picked ? ' pick' : ''}">
        <span class="oh"><input type="radio" name="d-${esc(c.key)}" data-pick="${esc(c.key)}" value="${esc(`${o.id}: ${o.name}`)}" ${o.id === picked ? 'checked' : ''} ${open ? '' : 'disabled'}><b>${inline(o.name)}</b></span>
        ${o.id === c.pick ? '<span class="spill c">recommended</span>' : ''}
        ${o.gains ? `<span class="od"><i class="grn">+</i>${inline(o.gains)}</span>` : ''}${o.costs ? `<span class="od"><i class="amb">&minus;</i>${inline(o.costs)}</span>` : ''}</label>`).join('')}
      </div>${c.because ? `<p class="t2"><b>Why:</b> ${inline(c.because)}</p>` : ''}</fieldset>`;
  }).join('');
}
