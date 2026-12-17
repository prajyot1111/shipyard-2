// Notes and questions on one part of a plan or result. The card keeps them; this draws them beside their part.
import { esc, inline } from './figures.js';

const $$ = (s, at = document) => [...at.querySelectorAll(s)];
const flat = (text) => text.replace(/\s+/g, ' ').trim();

/** How a part is named to the session: a figure by its title, a table by its first row, the rest by its first words. */
function near(el) {
  const head = el.querySelector('.fighead'), row = el.querySelector('tr,.sr'), legend = el.querySelector('legend');
  if (head) return flat([...head.children].filter((x) => x.matches('.lbl,b')).map((x) => x.textContent).join(': '));
  const text = flat(row ? [...row.children].map((c) => c.textContent).join(' | ') : legend ? [...legend.childNodes].map((x) => x.textContent).join(': ') : el.textContent) || flat(el.querySelector('img')?.alt || '');
  return text.length > 90 ? `${text.slice(0, 87).trimEnd()}...` : text;
}

/** Wrap every block of the document, and every decision, so something can be pinned to it. */
export function split(doc, call, open) {
  let section = '', n = 0;
  const wrap = (el, where) => {
    const box = document.createElement('div'), name = near(el);
    n += 1;
    box.className = 'part'; box.id = `p${n}`; box.dataset.section = where; box.dataset.near = name;
    el.replaceWith(box);
    box.append(el);
    if (open) box.insertAdjacentHTML('beforeend', `<button type="button" class="addnote" data-do="part" data-to="${box.id}" aria-label="Add a note or question on: ${esc(name)}" title="Note or question on this part">+</button>`);
    box.insertAdjacentHTML('beforeend', '<div class="pins"></div>');
  };
  for (const el of [...doc.children]) {
    if (el.matches('.fold3')) {
      const inside = flat(el.querySelector('summary b').textContent);
      for (const one of [...el.children]) if (!one.matches('summary,h3,h4,h5,hr')) wrap(one, inside);
    } else if (el.matches('h2')) section = flat(el.lastElementChild?.textContent || el.textContent);
    else if (!el.matches('h3,details,hr')) wrap(el, section);
  }
  for (const el of $$('.choice', call || document.createElement('div'))) wrap(el, 'Questions and decisions');
}

const at = (n) => $$('.part').find((p) => p.dataset.near === n.near && p.dataset.section === n.section) || $$('.part').find((p) => p.dataset.near === n.near);
const quote = (n) => (n.quote ? `<div class="pq">“${esc(n.quote)}”</div>` : '');
const noteHtml = (n, open, where = '') => `<div class="pin">${where}<span class="lbl">Your note</span>${quote(n)}<div class="pre">${esc(n.text)}</div>
  ${open ? `<button type="button" class="btn sm" data-do="part-drop" data-to="${n.n}">Remove</button>` : ''}</div>`;
const askHtml = (q, running, where = '') => `<div class="pin asked">${where}<span class="lbl">You asked</span>${quote(q)}<div class="pre">${esc(q.text)}</div>
  ${q.answer ? `<span class="lbl">The session</span><div class="pre">${inline(q.answer.text)}</div>` : `<div class="t3 small">${running ? 'The session is looking into it' : 'Not answered yet'}</div>`}</div>`;

/** Put every note and question beside its part; what no longer has one is listed with the decisions. */
export function pin(got, { open, running }) {
  const lost = [], by = new Map($$('.part').map((p) => [p, '']));
  const place = (n, html) => { const p = at(n); if (p) by.set(p, by.get(p) + html()); else lost.push(html(`<div class="t3 small">On a part that has changed: ${esc(n.near)}</div>`)); };
  for (const n of got.notes) place(n, (w) => noteHtml(n, open, w));
  for (const q of got.questions) place(q, (w) => askHtml(q, running, w));
  for (const [p, html] of by) { p.querySelector('.pins').innerHTML = html; if (html && !p.classList.contains('has')) p.closest('.fold3')?.setAttribute('open', ''); p.classList.toggle('has', !!html); }
  const count = got.notes.length, sum = document.getElementById('pinned');
  if (sum) sum.innerHTML = `${count ? `<p><b>${count} note${count === 1 ? '' : 's'} on parts</b> ${count === 1 ? 'goes' : 'go'} with this: ${got.notes.map((n) => [at(n), n]).filter(([p]) => p).map(([p, n]) => `<a href="#${p.id}">${esc(n.near.length > 40 ? `${n.near.slice(0, 40).replace(/\s+\S*$/, '')}...` : n.near)}</a>`).join(', ')}</p>` : ''}${lost.join('')}`;
}

/** Words selected inside one part get their own button, just under them. `pick` is told the part and the words. */
export function selecting(pick) {
  let timer;
  const gone = () => document.getElementById('onwords')?.remove();
  document.addEventListener('selectionchange', () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      gone();
      const s = getSelection(), words = flat(s.toString()), el = s.anchorNode?.parentElement?.closest('.part');
      if (s.isCollapsed || !words || !el?.querySelector('.addnote') || !el.contains(s.focusNode) || s.anchorNode.parentElement.closest('.pins')) return;
      const r = s.getRangeAt(0).getBoundingClientRect(), b = document.createElement('button');
      b.type = 'button'; b.id = 'onwords'; b.className = 'btn pri'; b.textContent = 'Note or question';
      b.style.top = `${r.bottom + scrollY + 10}px`;
      b.style.left = `${Math.max(10, Math.min(r.left + scrollX, innerWidth - 160))}px`;
      b.addEventListener('pointerdown', (e) => { e.preventDefault(); gone(); s.removeAllRanges(); pick(el, words.slice(0, 300)); });
      document.body.append(b);
    }, 150);
  });
}
