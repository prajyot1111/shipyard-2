// Real diagrams from a few plain lines. Each figure can be stepped through: Back, Next, Play.
// flow: boxes on a grid with data moving between them. sequence: who says what to whom.
// overlap: a Venn of two or three sets. bars: sizes side by side. summary: the short version.

export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
// Text in a figure may use **bold** and `code`.
export const inline = (s) => esc(s).replace(/`([^`]+)`/g, '<code>$1</code>').replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>');

const lines = (text) => text.split('\n').map((l) => l.trim()).filter((l) => l && !l.startsWith('//'));
const halves = (s) => { const [a, ...b] = s.split('|'); return [a.trim(), b.join('|').trim()]; };
const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches || new URLSearchParams(location.search).has('still');

function readStep(rest, known) {
  // "a -> b [what moves]: what happens"  or  "a: what happens"
  const colon = rest.search(/:(\s|$)/);
  if (colon < 0) throw Error(`a step needs ": what happens": ${rest}`);
  let head = rest.slice(0, colon).trim();
  const label = head.match(/\[([^\]]*)\]\s*$/);
  if (label) head = head.slice(0, label.index).trim();
  const path = head.split('->').map((s) => s.trim()).filter(Boolean);
  for (const id of path) if (!known.has(id)) throw Error(`step uses "${id}", which is not defined`);
  if (!path.length) throw Error(`a step names no box: ${rest}`);
  return { path, label: label ? label[1] : '', text: rest.slice(colon + 1).trim() };
}

// ---------- flow ----------

const BW = 156, BH = 68, GX = 240, GY = 134, PAD = 26;

function readFlow(text) {
  const boxes = new Map(), links = [], steps = [], bands = [], notes = [];
  for (const line of lines(text)) {
    const [word] = line.split(/\s/, 1), rest = line.slice(word.length).trim();
    if (word === 'box') {
      const m = rest.match(/^(\S+)\s+(\d+),(\d+)\s*(?:\[(\w+)\])?\s*(.*)$/);
      if (!m) throw Error(`write a box as: box id column,row [new] Name | detail: ${line}`);
      const [name, small] = halves(m[5]);
      boxes.set(m[1], { id: m[1], c: +m[2], r: +m[3], kind: m[4] || '', name, small });
    } else if (word === 'link') {
      const m = rest.match(/^(\S+)\s*(-->|->)\s*([^\s:]+)\s*(?::\s*(.*))?$/);
      if (!m) throw Error(`write a link as: link a -> b: label: ${line}`);
      links.push({ a: m[1], b: m[3], dashed: m[2] === '-->', label: m[4] || '' });
    } else if (word === 'band' || word === 'note') {
      const m = rest.match(/^(\d+),(\d+)(?:\s+(\d+),(\d+))?\s+(.*)$/);
      if (!m) throw Error(`write it as: ${word} column,row ${word === 'band' ? 'column,row ' : ''}text: ${line}`);
      (word === 'band' ? bands : notes).push({ c: +m[1], r: +m[2], c2: +(m[3] || m[1]), r2: +(m[4] || m[2]), text: m[5] });
    } else if (word === 'step') steps.push(rest);
    else throw Error(`flow does not know "${word}"`);
  }
  const seen = steps.map((s) => readStep(s, boxes));
  for (const l of links) for (const id of [l.a, l.b]) if (!boxes.has(id)) throw Error(`link uses "${id}", which is not a box`);
  const has = (a, b) => links.some((l) => l.a === a && l.b === b);
  for (const s of seen) s.path.slice(1).forEach((b, i) => { if (!has(s.path[i], b)) links.push({ a: s.path[i], b, label: '' }); });
  if (!boxes.size) throw Error('a flow needs boxes');
  return { boxes, links, steps: seen, bands, notes };
}

function route(a, b, shift, taken) {
  const ax = a.x + BW / 2, ay = a.y + BH / 2, bx = b.x + BW / 2, by = b.y + BH / 2;
  const dc = Math.sign(b.c - a.c), dr = Math.sign(b.r - a.r);
  const blocked = (c1, r1, c2, r2) => [...taken].some((k) => {
    const [c, r] = k.split(',').map(Number);
    return c >= Math.min(c1, c2) && c <= Math.max(c1, c2) && r >= Math.min(r1, r2) && r <= Math.max(r1, r2)
      && !(c === a.c && r === a.r) && !(c === b.c && r === b.r);
  });
  const side = (box, d) => box.x + (d > 0 ? BW : 0), edge = (box, d) => box.y + (d > 0 ? BH : 0);
  if (!dr && !blocked(a.c, a.r, b.c, b.r)) return [[side(a, dc), ay + shift], [side(b, -dc), by + shift]];
  if (!dc && !blocked(a.c, a.r, b.c, b.r)) return [[ax + shift, edge(a, dr)], [bx + shift, edge(b, -dr)]];
  if (!dr) { const y = a.y + BH + 34 + Math.abs(shift); return [[ax + shift, a.y + BH], [ax + shift, y], [bx - shift, y], [bx - shift, b.y + BH]]; }
  if (!dc) { const x = a.x + BW + 40 + Math.abs(shift); return [[a.x + BW, ay + shift], [x, ay + shift], [x, by - shift], [b.x + BW, by - shift]]; }
  // Across then down, or down then across, whichever has nothing in the way.
  if (!blocked(a.c, a.r, b.c, a.r)) return [[side(a, dc), ay + shift], [bx - shift, ay + shift], [bx - shift, edge(b, -dr)]];
  if (!blocked(a.c, a.r, a.c, b.r)) return [[ax + shift, edge(a, dr)], [ax + shift, by + shift], [side(b, -dc), by + shift]];
  const x = side(b, -dc) - dc * 46;
  return [[side(a, dc), ay + shift], [x, ay + shift], [x, by + shift], [side(b, -dc), by + shift]];
}

const d = (pts) => pts.map(([x, y], i) => `${i ? 'L' : 'M'}${x} ${y}`).join(' ');

function middle(pts) {
  const parts = pts.slice(1).map((p, i) => [pts[i], p, Math.hypot(p[0] - pts[i][0], p[1] - pts[i][1])]);
  let half = parts.reduce((t, p) => t + p[2], 0) / 2;
  for (const [p, q, n] of parts) { if (half <= n) return [p[0] + (q[0] - p[0]) * half / n, p[1] + (q[1] - p[1]) * half / n, Math.abs(q[0] - p[0]) < 1]; half -= n; }
  return [...pts[0], false];
}

const html = (x, y, w, h, cls, inner) => `<foreignObject x="${x}" y="${y}" width="${w}" height="${h}"><div xmlns="http://www.w3.org/1999/xhtml" class="${cls}">${inner}</div></foreignObject>`;

function drawFlow(m) {
  const all = [...m.boxes.values()], taken = new Set(all.map((b) => `${b.c},${b.r}`));
  const c0 = Math.min(...all.map((b) => b.c)), r0 = Math.min(...all.map((b) => b.r));
  const X = (c) => PAD + (c - c0) * GX, Y = (r) => PAD + 6 + (r - r0) * GY;
  for (const b of all) { b.x = X(b.c); b.y = Y(b.r); }
  let w = 0, h = 0;
  const grow = (x, y) => { w = Math.max(w, x); h = Math.max(h, y); };
  for (const b of all) grow(b.x + BW + PAD, b.y + BH + PAD);
  let out = '';
  for (const b of m.bands) {
    const x = X(b.c) - 18, y = Y(b.r) - 24, bw = (b.c2 - b.c) * GX + BW + 36, bh = (b.r2 - b.r) * GY + BH + 40;
    grow(x + bw + 8, y + bh + 8);
    out += `<rect class="band" x="${x}" y="${y}" width="${bw}" height="${bh}" rx="14"/><text class="bandt" x="${x + 12}" y="${y + 16}">${esc(b.text)}</text>`;
  }
  let labels = '';
  for (const l of m.links) {
    const twin = m.links.some((o) => o.a === l.b && o.b === l.a);
    const pts = route(m.boxes.get(l.a), m.boxes.get(l.b), twin ? (l.a < l.b ? -11 : 11) : 0, taken);
    for (const p of pts) grow(p[0] + 14, p[1] + 14);
    out += `<path class="ln${l.dashed ? ' dash' : ''}" data-link="${esc(l.a)}>${esc(l.b)}" d="${d(pts)}"/>`;
    if (l.label) {
      const [x, y, upright] = middle(pts);
      labels += upright ? html(x + 8, y - 18, 130, 36, 'dl left', `<span>${inline(l.label)}</span>`)
        : html(x - 42, y - 40, 84, 36, 'dl', `<span>${inline(l.label)}</span>`);
    }
  }
  for (const b of all) {
    const tag = { new: 'new', changed: 'changed', gone: 'removed' }[b.kind];
    out += html(b.x, b.y, BW, BH, `dbox ${esc(b.kind)}" data-box="${esc(b.id)}`,
      `${tag ? `<em>${tag}</em>` : ''}<b>${inline(b.name)}</b>${b.small ? `<small>${inline(b.small)}</small>` : ''}`);
  }
  for (const n of m.notes) { out += html(X(n.c), Y(n.r), (n.c2 - n.c) * GX + BW, BH, 'dnote', inline(n.text)); grow(X(n.c2) + BW + PAD, Y(n.r) + BH + 10); }
  const legend = [['new', 'new'], ['changed', 'changed'], ['gone', 'removed']].filter(([k]) => all.some((b) => b.kind === k));
  return { w, h, svg: out + labels, steps: m.steps, legend };
}

// ---------- sequence ----------

function readSequence(text) {
  const who = new Map(), steps = [], loops = [];
  for (const line of lines(text)) {
    const [word] = line.split(/\s/, 1), rest = line.slice(word.length).trim();
    if (word === 'who') {
      const m = rest.match(/^(\S+)\s+(?:\[(\w+)\]\s*)?(.+)$/);
      if (!m) throw Error(`write it as: who id Name | detail: ${line}`);
      const [name, small] = halves(m[3]);
      who.set(m[1], { i: who.size, kind: m[2] || '', name, small });
    } else if (word === 'step') steps.push(readStep(rest, who));
    else if (word === 'loop') {
      const m = rest.match(/^(\d+)-(\d+)\s+(.*)$/);
      if (!m) throw Error(`write it as: loop 2-4 until the last row: ${line}`);
      loops.push({ from: +m[1], to: +m[2], text: m[3] });
    } else throw Error(`sequence does not know "${word}"`);
  }
  if (who.size < 2 || !steps.length) throw Error('a sequence needs two or more "who" lines and a "step"');
  return { who, steps, loops };
}

function drawSequence(m) {
  const W = 168, G = 224, top = 86, row = 46, x = (id) => PAD + m.who.get(id).i * G + W / 2, y = (i) => top + 22 + i * row + 20 * m.loops.filter((l) => l.from - 1 <= i).length;
  const w = PAD * 2 + (m.who.size - 1) * G + W, h = y(m.steps.length - 1) + 44;
  let out = '';
  for (const l of m.loops) out += `<rect class="band" x="6" y="${y(l.from - 1) - 44}" width="${w - 12}" height="${y(l.to - 1) - y(l.from - 1) + 60}" rx="12"/><text class="bandt" x="16" y="${y(l.from - 1) - 29}">${esc(l.text)}</text>`;
  for (const [id, p] of m.who) {
    out += `<path class="life" d="M${x(id)} 76 V${h - 8}"/>` + html(x(id) - W / 2, 14, W, 62, `dbox ${esc(p.kind)}" data-box="${esc(id)}`, `<b>${inline(p.name)}</b>${p.small ? `<small>${inline(p.small)}</small>` : ''}`);
  }
  m.steps.forEach((s, i) => {
    const a = x(s.path[0]), self = s.path.length < 2 || s.path[1] === s.path[0], b = self ? a + 40 : x(s.path[1]);
    out += self ? `<path class="ln" data-step="${i}" d="M${a} ${y(i) - 8} H${b} V${y(i) + 8} H${a + 2}"/>` : `<path class="ln" data-step="${i}" d="M${a} ${y(i)} H${b - Math.sign(b - a) * 2}"/>`;
    const lw = self ? 170 : Math.abs(b - a) - 16;
    out += self ? html(b + 8, y(i) - 10, lw, 20, `dl left one" data-step="${i}`, `<span>${inline(s.label)}</span>`)
      : html(Math.min(a, b) + 8, y(i) - 23, lw, 20, `dl one" data-step="${i}`, `<span>${inline(s.label)}</span>`);
  });
  return { w, h, svg: out, steps: m.steps, legend: [], inOrder: true };
}

// ---------- overlap ----------

function readOverlap(text) {
  const sets = [], put = [];
  for (const line of lines(text)) {
    const [word] = line.split(/\s/, 1), rest = line.slice(word.length).trim();
    const m = rest.match(/^(\S+)\s+(?:\[(pick)\]\s*)?(.+)$/);
    if (!m) throw Error(`could not read: ${line}`);
    const [name, small] = halves(m[3]);
    if (word === 'set') sets.push({ id: m[1], name: m[3] });
    else if (word === 'put') put.push({ ids: m[1].split('+').sort(), pick: !!m[2], name, small });
    else throw Error(`overlap does not know "${word}"`);
  }
  if (sets.length < 2 || sets.length > 3) throw Error('an overlap has two or three sets');
  for (const p of put) for (const id of p.ids) if (!sets.some((s) => s.id === id)) throw Error(`"${id}" is not a set`);
  return { sets, put };
}

function drawOverlap({ sets, put }) {
  const three = sets.length === 3, R = 124;
  const at = three ? [[290, 152], [430, 152], [360, 262]] : [[285, 160], [435, 160]];
  const tone = ['var(--ac)', 'var(--you)', 'var(--amb)'], h = three ? 430 : 320;
  const names = three ? [[6, 34, 158, 'right'], [556, 34, 158, 'left'], [240, 392, 240, '']] : [[6, 34, 150, 'right'], [564, 34, 150, 'left']];
  const spot = three ? { 0: [228, 118], 1: [492, 118], 2: [360, 326], '0,1': [360, 88], '0,2': [276, 226], '1,2': [444, 226], '0,1,2': [360, 180] }
    : { 0: [226, 160], 1: [494, 160], '0,1': [360, 160] };
  let out = sets.map((s, i) => `<circle cx="${at[i][0]}" cy="${at[i][1]}" r="${R}" style="fill:${tone[i]};stroke:${tone[i]}" class="ring"/>`).join('');
  sets.forEach((s, i) => { const [x, y, w, side] = names[i]; out += html(x, y, w, 36, `dl set ${side}`, `<span>${inline(s.name)}</span>`); });
  const used = {};
  for (const p of put) {
    const key = p.ids.map((id) => sets.findIndex((s) => s.id === id)).sort().join(','), n = used[key] = (used[key] || 0) + 1;
    const [x, y] = spot[key], w = key.includes(',') ? 112 : 124;
    out += html(x - w / 2, y - 30 + (n - 1) * 56, w, 60, `venn${p.pick ? ' pick' : ''}`, `<b>${inline(p.name)}</b>${p.small ? `<small>${inline(p.small)}</small>` : ''}`);
  }
  return { w: 720, h, svg: out, steps: [], legend: [] };
}

// ---------- the two that are not drawings ----------

function bars(text) {
  const rows = lines(text).map((l) => { const [name, n, shown] = l.split('|').map((s) => s.trim()); return { name, n: Number(n), shown: shown || n, warn: /\bwarn\b/.test(l.split('|')[3] || '') }; });
  if (rows.some((r) => !Number.isFinite(r.n))) throw Error('write each bar as: Name | number | how to show it');
  const most = Math.max(...rows.map((r) => r.n), 1);
  return `<div class="bars">${rows.map((r) => `<div class="brow"><span>${inline(r.name)}</span><div class="btrack"><i class="${r.warn ? 'warn' : ''}" style="width:${Math.max(0.6, r.n / most * 100)}%"></i></div><span class="mono">${esc(r.shown)}</span></div>`).join('')}</div>`;
}

const summary = (text) => `<div class="short">${lines(text).map(halves).map(([k, v]) => `<div class="sr"><span class="lbl">${esc(k)}</span><span>${inline(v)}</span></div>`).join('')}</div>`;

// ---------- one figure, with its steps ----------

const KINDS = { flow: (t) => drawFlow(readFlow(t)), sequence: (t) => drawSequence(readSequence(t)), overlap: (t) => drawOverlap(readOverlap(t)) };
export const isFigure = (kind) => kind in KINDS || kind === 'bars' || kind === 'summary';
let made = 0;

export function figure(kind, title, text, number) {
  const host = document.createElement(kind === 'summary' ? 'div' : 'figure');
  try {
    if (kind === 'summary') { host.innerHTML = summary(text); return host; }
    host.className = 'fig';
    const head = `<figcaption class="fighead"><span class="lbl">Figure ${number}</span><b>${inline(title)}</b>`;
    if (kind === 'bars') { host.innerHTML = `${head}</figcaption>${bars(text)}`; return host; }
    const f = KINDS[kind](text), id = `arrow${++made}`;
    const controls = f.steps.length ? `<span class="ctl2"><button type="button" class="btn sm" data-go="back">Back</button><button type="button" class="btn sm" data-go="play">Play</button><button type="button" class="btn sm" data-go="next">Next</button></span>` : '';
    const legend = f.legend.length ? `<span class="legend">${f.legend.map(([k, n]) => `<span><i class="${k}"></i>${n}</span>`).join('')}</span>` : '';
    host.innerHTML = `${head}${legend}${controls}</figcaption>
      <div class="canvas"><svg viewBox="0 0 ${f.w} ${f.h}" style="max-width:${f.w}px;min-width:${Math.min(f.w, 560)}px" role="img" aria-label="${esc(title)}">
      <defs><marker id="${id}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="context-stroke"/></marker></defs>
      ${f.svg}<g class="pkt" hidden><rect rx="9" height="20" y="-10"/><text dy="4" text-anchor="middle"></text></g></svg></div>
      ${f.steps.length ? `<ol class="caps">${f.steps.map((s, i) => `<li><button type="button" data-step="${i}"><span class="cn">${i + 1}</span><span>${inline(s.text)}</span></button></li>`).join('')}</ol>` : ''}`;
    for (const path of host.querySelectorAll('.ln')) path.setAttribute('marker-end', `url(#${id})`);
    if (f.steps.length) stepper(host, f);
  } catch (error) {
    console.error(`Figure ${number || ''} (${kind}): ${error.message}`);
    host.className = 'fig broken';
    host.innerHTML = `<p><b>This ${esc(kind)} could not be drawn:</b> ${esc(error.message)}</p><pre>${esc(text)}</pre>`;
  }
  return host;
}

function stepper(host, f) {
  let now = -1, timer = null, frame = null;
  const $ = (s) => host.querySelector(s), $$ = (s) => host.querySelectorAll(s);
  const packet = $('.pkt');

  function travel(paths, label) {
    cancelAnimationFrame(frame);
    packet.toggleAttribute('hidden', !label || !paths.length);
    if (!label || !paths.length) return;
    const words = packet.querySelector('text'), box = packet.querySelector('rect');
    words.textContent = label;
    const w = words.getComputedTextLength() + 16;
    box.setAttribute('width', w); box.setAttribute('x', -w / 2);
    const sizes = paths.map((p) => p.getTotalLength()), total = sizes.reduce((a, b) => a + b, 0);
    const place = (far) => { let i = 0; while (i < paths.length - 1 && far > sizes[i]) far -= sizes[i++]; const p = paths[i].getPointAtLength(far); packet.setAttribute('transform', `translate(${p.x} ${p.y})`); };
    const rest = sizes[sizes.length - 1] / 2 + total - sizes[sizes.length - 1];
    if (f.inOrder || still()) { packet.toggleAttribute('hidden', !!f.inOrder); return place(rest); }
    const start = performance.now(), time = Math.min(2200, 700 + total * 2.2);
    // Travel the whole way, then rest half way along the last line where it can be read.
    const move = (t) => {
      const part = (t - start) / time;
      if (part < 1) place(total * (part < 0.5 ? 2 * part * part : 1 - 2 * (1 - part) ** 2));
      else place(rest);
      if (part < 1 && host.isConnected) frame = requestAnimationFrame(move);
    };
    frame = requestAnimationFrame(move);
  }

  function show(i) {
    now = i;
    const s = f.steps[i];
    host.classList.toggle('stepping', i >= 0);
    $$('.caps button').forEach((b, n) => { b.classList.toggle('on', n === i); b.setAttribute('aria-current', n === i ? 'step' : 'false'); });
    $$('[data-box]').forEach((b) => b.classList.toggle('on', !!s && s.path.includes(b.dataset.box)));
    let lit = [];
    if (f.inOrder) {
      $$('.ln[data-step], .dl[data-step]').forEach((p) => { p.classList.toggle('on', +p.dataset.step === i); p.classList.toggle('past', i >= 0 && +p.dataset.step < i); });
    } else {
      const want = s ? s.path.slice(1).map((b, n) => `${s.path[n]}>${b}`) : [];
      const by = new Map([...$$('.ln')].map((p) => [p.dataset.link, p]));
      for (const [k, p] of by) p.classList.toggle('on', want.includes(k));
      lit = want.map((k) => by.get(k)).filter(Boolean);
    }
    travel(lit, s && !f.inOrder ? s.label : '');
    $('[data-go=back]').disabled = i < 0;
    $('[data-go=next]').disabled = i >= f.steps.length - 1;
  }
  const stop = () => { clearInterval(timer); timer = null; $('[data-go=play]').textContent = 'Play'; };
  host.addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    if (b.dataset.step) { stop(); return show(+b.dataset.step); }
    if (b.dataset.go === 'back') { stop(); show(now - 1); }
    if (b.dataset.go === 'next') { stop(); show(now + 1); }
    if (b.dataset.go === 'play') {
      if (timer) return stop();
      b.textContent = 'Pause';
      show(now >= f.steps.length - 1 ? 0 : now + 1);
      timer = setInterval(() => { if (!host.isConnected || now >= f.steps.length - 1) return stop(); show(now + 1); }, 2900);
    }
  });
  $('[data-go=back]').disabled = true;
}
