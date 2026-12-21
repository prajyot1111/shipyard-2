// The New card form: what is wanted, which repos, what kind, and the rest folded away. It offers only what each repo's settings allow.
import { esc } from './figures.js';

export const TYPES = [['work', 'Work'], ['research', 'Research'], ['personal', 'Personal']];
export const KINDS = [['feature', 'Feature'], ['bug', 'Bug'], ['chore', 'Chore'], ['review', 'Review a PR']];
export const EXTRAS = [['unit_tests', 'New unit tests'], ['screenshots', 'Screenshots'], ['design_doc', 'How it works'], ['test_doc', 'How to test by hand'], ['rich_story', 'Fill in the story']];
export const BOXES = ['attended', 'stack', ...EXTRAS.map(([k]) => k)];

export const pick = (name, list, on) => list.map(([v, label]) => `<label class="sw"><input type="radio" name="${name}" value="${v}" ${v === on ? 'checked' : ''}><span>${label}</span></label>`).join('');
export const chip = (name, value, label, on = false, more = '') => `<label class="chip" ${more}><input type="checkbox" name="${name}" value="${esc(value)}" ${on ? 'checked' : ''}><span>${esc(label)}</span></label>`;
export const text = (name, label, hint, more = '') => `<label class="f" ${more}><span>${label}</span><input class="search" name="${name}" placeholder="${esc(hint)}"></label>`;

function html(teams, space, own) {
  return `<form method="dialog" class="nc"><header><h2>New card</h2><div class="seg" role="radiogroup" aria-label="Type">${pick('type', TYPES.filter(([t]) => t !== 'personal' || own), 'work')}</div><span class="gap"></span><button class="ibtn" value="no" formnovalidate aria-label="Close without filing">✕</button></header>
    <div class="ncb" data-keep="nc">
      <div class="wish"><textarea name="words" rows="5" required aria-label="What should get done?" placeholder="What should get done? Your exact words go on the card."></textarea><input name="title" aria-label="Title" placeholder="Title, if not your first sentence"></div>
      <section data-not="personal"><h3>Repos <span class="t3" id="nrepo"></span></h3>
        ${teams.map((s) => `${teams.length > 1 ? `<div class="lbl">${esc(s.name)}</div>` : ''}<div class="chips" data-team="${esc(s.name)}">${s.repos.map((r) => chip('repos', `${s.name}|${r}`, r)).join('') || '<span class="t3">No repos are set up here.</span>'}</div>`).join('')}
        <p class="t3 small" id="mates" hidden></p><div id="places"></div></section>
      <section data-only="work"><h3>Kind</h3><div class="seg kinds" role="radiogroup" aria-label="Kind">${pick('kind', KINDS, space.options.kind)}</div>
        <label class="f" id="prno"><span>Pull request to review</span><input class="search" name="review_pr" inputmode="numeric" pattern="[0-9]+" title="Its number" placeholder="Its number, such as 4150"></label></section>
      <label class="switch" data-not="personal"><input type="checkbox" role="switch" name="attended"><span><b>Show me the plan first</b><span class="t3">It waits for your yes before it goes on. The result always waits for you.</span></span></label>
      <details class="fold" data-not="personal"><summary><b>More options</b></summary><div class="in">
        <div class="grid">
          <label class="f"><span>Model</span><select class="search" name="model"></select></label>
          ${text('story', 'Story', 'Empty makes one; or its id, or none', 'data-tracker')}
          ${text('after', 'Start after', 's-4, s-7')}
          ${text('pair', 'Other half, as its own card', 's-12')}
          ${text('short', 'Name for its session', 'Two or three words')}
        </div>
        <label class="check" id="stack"><input type="checkbox" name="stack"> Build on that card's branch, before it has merged</label>
        <label class="f"><span>Guidance</span><textarea class="ta" name="guidance" rows="2" placeholder="Backend only, reuse X"></textarea></label>
        <div class="f" data-only="work" id="extras"><span>In the result</span><div class="chips">${EXTRAS.map(([k, t]) => chip(k, 'on', t, false, k === 'rich_story' ? 'data-tracker' : '')).join('')}</div></div></div></details>
    </div>
    <footer><p class="t2 small" id="says" aria-live="polite"></p><button class="btn" value="no" formnovalidate>Cancel</button><button class="btn pri" value="yes">Add to Inbox</button></footer></form>`;
}

/** Ask for a new card. Resolves with what /api/file takes, or null when cancelled. */
export function newCard(state) {
  const teams = state.spaces.filter((s) => s.name !== 'personal'), own = state.spaces.some((s) => s.name === 'personal'), first = teams[0] || state.spaces[0];
  const box = document.getElementById('ask');
  box.className = 'wide2'; box.innerHTML = html(teams, first, own);
  const form = box.querySelector('form'), $ = (s) => form.querySelector(s), $$ = (s) => [...form.querySelectorAll(s)];
  const bases = {}; // typed here, by repo, and kept while chips come and go
  let picked = [], space = null; // picked: the repos in the order they were chosen. The first is where its session starts
  const type = () => form.type.value, review = () => type() === 'work' && form.kind.value === 'review';

  function team(next) { // another team brings its own defaults
    if (space === next) return;
    space = next;
    for (const [k] of EXTRAS) form[k].checked = !!space.options[k];
    form.attended.checked = space.options.autonomy === 'attended';
    form.model.innerHTML = [...new Set([space.model, 'opus', 'sonnet', 'haiku'])].map((m) => `<option>${esc(m)}</option>`).join('');
  }
  function choose(input) {
    const [name, repo] = input.value.split('|');
    if (name !== space.name) { picked = []; team(teams.find((s) => s.name === name)); }
    picked = !input.checked ? picked.filter((r) => r !== repo) : review() ? [repo] : [...picked, repo];
  }
  function show() {
    if (review()) picked = picked.slice(0, 1);
    for (const el of $$('[data-only]')) el.hidden = el.dataset.only !== type();
    for (const el of $$('[data-not]')) el.hidden = el.dataset.not === type();
    for (const el of $$('[data-tracker]')) el.hidden = !space.tracker;
    $('#prno').hidden = !review(); form.review_pr.required = review();
    $('#extras').hidden = type() !== 'work' || review();
    $('#stack').hidden = !form.after.value.trim();
    const mates = review() ? [] : space.repos.filter((r) => !picked.includes(r) && picked.some((p) => space.together[p].includes(r) || space.together[r].includes(p)));
    for (const input of $$('[name=repos]')) {
      const [name, repo] = input.value.split('|'), mine = name === space.name;
      input.checked = mine && picked.includes(repo);
      input.parentElement.classList.toggle('mate', mine && mates.includes(repo));
      input.parentElement.classList.toggle('dim', !mine && picked.length > 0);
    }
    $('#nrepo').textContent = review() ? 'the one the pull request is in' : 'one or more';
    $('#mates').hidden = !mates.length;
    $(`[data-team="${CSS.escape(space.name)}"]`)?.after($('#mates'));
    $('#mates').textContent = mates.length ? `${mates.join(' and ')} often ${mates.length > 1 ? 'change' : 'changes'} with ${picked.join(' and ')}.` : '';
    const places = $('#places'), of = JSON.stringify([space.name, picked, review()]);
    if (places.dataset.of !== of) {
      places.dataset.of = of;
      places.innerHTML = review() ? '' : picked.map((r, i) => `<label class="place"><b>${esc(r)}</b><span class="t3">${picked.length > 1 && !i ? 'starts here, ' : ''}goes into</span><input class="search" data-base="${esc(r)}" value="${esc(bases[r] || '')}" placeholder="${esc(space.base[r])}" list="b-${esc(r)}" aria-label="Base branch in ${esc(r)}"><datalist id="b-${esc(r)}">${space.bases[r].map((b) => `<option value="${esc(b)}">`).join('')}</datalist></label>`).join('');
    }
    $('#says').textContent = type() === 'personal' ? 'A to-do of your own. No session works on it.' : !picked.length ? 'No repo yet. It needs one before it can start.' : `${picked.join(' + ')} · ${form.attended.checked ? 'you approve the plan' : review() || type() === 'research' ? 'goes straight to the findings' : 'goes straight to building'}`;
  }
  form.addEventListener('input', (e) => {
    if (e.target.name === 'repos') choose(e.target);
    if (e.target.dataset.base) bases[e.target.dataset.base] = e.target.value.trim();
    show();
  });
  form.addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) form.requestSubmit($('[value=yes]')); });
  // Enter in a small field would press the first button, which closes the form.
  form.addEventListener('keydown', (e) => { if (e.key === 'Enter' && e.target.matches('input') && !e.metaKey && !e.ctrlKey) e.preventDefault(); });

  team(first); show();
  box.returnValue = 'no'; box.showModal(); form.words.focus();
  return new Promise((done) => {
    box.onclose = () => {
      box.className = '';
      if (box.returnValue !== 'yes') return done(null);
      const got = Object.fromEntries(['words', 'title', 'model', 'story', 'after', 'pair', 'short', 'guidance'].map((k) => [k, form[k].value]));
      if (type() === 'personal') return done({ words: got.words, title: got.title, space: 'personal' });
      const [repo = '', ...others] = picked, base = (r) => bases[r] || '';
      return done({ ...got, space: space.name, repo, base: review() ? '' : base(repo), others: others.map((r) => ({ repo: r, base: base(r) })), kind: type() === 'research' ? 'research' : form.kind.value,
        ...(review() && { review_pr: form.review_pr.value }), ...Object.fromEntries(BOXES.map((k) => [k, form[k].checked])), stack: form.stack.checked && !!got.after.trim() });
    };
  });
}
