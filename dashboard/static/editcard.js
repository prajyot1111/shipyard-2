// The Edit form, one for every stage. The server says which fields can change now, and only those are shown: all of them before a
// card starts, most while its session plans or builds, its names after that. What fits another space is worked out there too.
// The form stays open until the server has taken the change.
import { esc } from './figures.js';
import { KINDS, EXTRAS, BOXES, pick, chip, text } from './newcard.js';

const TEXTS = ['title', 'ask', 'model', 'branch', 'review_pr', 'story', 'after', 'pair', 'short', 'guidance'];
const NAMED = { space: 'space', branch: 'branch name', repos: 'repos', kind: 'kind', ask: 'request', guidance: 'guidance', autonomy: 'plan approval', model: 'model', story: 'story', after: 'what it starts after', pair: 'other half' };
/** What saving does at this stage. */
const MEANS = {
  planning: 'Its session is told what changed, old and new, and plans with it.',
  plan_ready: 'A new request, guidance, kind, repo or base sends the waiting plan back, and the session plans again. Anything else goes with your answer to the plan.',
  building: 'Its session is told what changed, old and new, and works it in. A new base makes it move its commits, and test and review again.',
};
const OF_SPACE = ['story', 'review_pr', 'stack']; // these come from the server when the space changes, whatever was typed

function html(id, state) {
  return `<form method="dialog" class="nc edit"><header><h2>Edit ${esc(id)}</h2><span class="gap"></span><button class="ibtn" value="no" formnovalidate aria-label="Close without saving">✕</button></header>
    <div class="ncb"><fieldset id="all">
      <label class="f" data-f="space"><span>Space</span><select class="search" name="space">${state.spaces.map((s) => `<option>${esc(s.name)}</option>`).join('')}</select></label>
      <div class="flags" id="flags" role="status" hidden></div>
      <label class="f"><span>Title</span><input class="search" name="title" required></label>
      <label class="f" data-f="ask"><span>What should get done</span><textarea class="ta" name="ask" rows="6" required></textarea></label>
      <section data-work data-f="repos"><h3>Repos <span class="t3" id="nrepo"></span></h3><div class="chips" id="repos"></div><div id="places"></div></section>
      <section data-work data-f="kind"><h3>Kind</h3><div class="seg kinds" role="radiogroup" aria-label="Kind">${pick('kind', [...KINDS, ['research', 'Research']], '')}</div>
        <label class="f" id="prno"><span>Pull request to review</span><input class="search" name="review_pr" inputmode="numeric" pattern="[0-9]+" title="Its number" placeholder="Its number, such as 4150"></label></section>
      <label class="switch" data-work data-f="autonomy"><input type="checkbox" role="switch" name="attended"><span><b>Show me the plan first</b><span class="t3" id="first"></span></span></label>
      <details class="fold" data-work id="more"><summary><b>More options</b></summary><div class="in">
        <div class="grid">
          <label class="f" data-f="model"><span>Model</span><input class="search" name="model" list="models" required><datalist id="models"></datalist></label>
          ${text('story', 'Story', 'create, none, or its id', 'data-tracker data-f="story"')}
          ${text('branch', 'Branch name', 'Empty makes one from the title', 'data-f=\"branch\"')}
          ${text('after', 'Start after', 's-4, s-7', 'data-f=\"after\"')}
          ${text('pair', 'Other half, as its own card', 's-12', 'data-f=\"pair\"')}
          ${text('short', 'Name for its session', 'Two or three words')}
        </div>
        <label class="check" id="stack"><input type="checkbox" name="stack"> Build on that card's branch, before it has merged</label>
        <label class="f" data-f="guidance"><span>Guidance</span><textarea class="ta" name="guidance" rows="2" placeholder="Backend only, reuse X"></textarea></label>
        <div class="f" id="extras"><span>In the result</span><div class="chips">${EXTRAS.map(([k, t]) => chip(k, 'on', t, false, k === 'rich_story' ? 'data-tracker' : '')).join('')}</div></div></div></details>
      <p class="t3 small" id="fixed" hidden></p>
    </fieldset></div>
    <footer><p class="t2 small" id="says" role="status"></p><button class="btn" value="no" formnovalidate>Cancel</button><button class="btn pri" value="yes">Save</button></footer></form>`;
}

/** Open the form on `now`, what the server says of the card. `done` resolves with what it said on saving, or null when closed.
    `see` tells the form of each new state, so it locks while the card starts. */
export function editCard(id, state, now, { fit, save }) {
  const box = document.getElementById('ask');
  box.className = 'wide2'; box.innerHTML = html(id, state);
  const form = box.querySelector('form'), $ = (s) => form.querySelector(s), $$ = (s) => [...form.querySelectorAll(s)];
  const seen = now.seen, can = (k) => now.open.includes(k), early = ['inbox', 'assigned'].includes(now.stage), names = now.open.length <= 2;
  let was = null, repos = [], space = null, asked = 0, waiting = false, lock = '', wrong = '';
  const review = () => form.kind.value === 'review';
  const read = () => ({ space: form.space.value, ...Object.fromEntries(TEXTS.map((k) => [k, form[k].value.trim()])), kind: form.kind.value, attended: form.attended.checked,
    ...Object.fromEntries(BOXES.filter((k) => k !== 'attended').map((k) => [k, form[k].checked])), repos: repos.map((r) => ({ ...r })) });

  /** Show what the server gave. In another space, what the person typed stays, unless it belonged to the old one. */
  function fill(got) {
    const f = { ...got.fields, attended: got.fields.autonomy === 'attended' }, typed = was && read();
    space = state.spaces.find((s) => s.name === f.space);
    for (const k of [...TEXTS, 'kind', ...BOXES]) {
      const value = typed && !OF_SPACE.includes(k) && typed[k] !== was[k] ? typed[k] : f[k];
      if (BOXES.includes(k)) form[k].checked = value; else form[k].value = value;
    }
    form.space.value = f.space;
    repos = f.repos.map((r) => ({ ...r }));
    was = { ...f, repos: f.repos };
    $('#models').innerHTML = [...new Set([space.model, 'opus', 'sonnet', 'haiku'])].map((m) => `<option value="${esc(m)}">`).join('');
    $('#flags').hidden = !got.notes.length;
    $('#flags').innerHTML = got.notes.length ? `<b>What changed to fit ${esc(f.space)}</b>${got.notes.map((n) => `<span>${esc(n)}</span>`).join('')}` : '';
    $('#repos').innerHTML = space.repos.map((r) => chip('repos', r, r)).join('') || '<span class="t3">No repos are set up here.</span>';
    $('#places').dataset.of = '';
  }
  function show() {
    if (review()) repos = repos.slice(0, 1);
    const own = space.name === 'personal' && !space.repos.length, mine = repos.map((r) => r.repo), half = now.made.length > 0;
    for (const el of $$('[data-work]')) el.hidden = own;
    for (const el of $$('[data-tracker]')) el.hidden = !space.tracker;
    for (const el of $$('[data-f]')) el.hidden ||= !can(el.dataset.f) || (el.dataset.f === 'space' && state.spaces.length < 2);
    $('#prno').hidden = !review(); form.review_pr.required = review() && !own;
    $('#extras').hidden = review() || form.kind.value === 'research' || !can('screenshots');
    $('#stack').hidden = !can('stack') || !form.after.value.trim();
    for (const i of $$('[name=kind]')) i.parentElement.hidden = now.kinds.length > 0 && !now.kinds.includes(i.value);
    if (names) for (const el of $$('[data-work]')) el.hidden = el.id !== 'more';
    $('#first').textContent = now.stage === 'building' ? 'It is past its plan. When this is on, a new request is planned again first, and that plan waits for your yes.' : 'It waits for your yes before it goes on. The result always waits for you.';
    $('#nrepo').textContent = review() ? 'the one the pull request is in' : 'one or more';
    for (const i of $$('[name=repos]')) { i.checked = mine.includes(i.value); i.disabled = now.stays.includes(i.value); }
    form.space.disabled = half; form.branch.disabled = now.made.includes(mine[0]); form.review_pr.disabled = half;
    form.story.disabled = early && !!now.story && form.space.value === now.fields.space;
    if (form.story.disabled) form.story.value = now.story;
    const places = $('#places'), of = JSON.stringify([space.name, mine, review()]);
    if (places.dataset.of !== of) {
      places.dataset.of = of;
      places.innerHTML = review() ? '' : repos.map(({ repo: r, base }, i) => `<label class="place"><b>${esc(r)}</b><span class="t3">${repos.length > 1 && !i ? 'starts here, ' : ''}goes into</span><input class="search" data-base="${esc(r)}" value="${esc(base)}" placeholder="${esc(space.base[r])}" list="b-${esc(r)}" aria-label="Base branch in ${esc(r)}" ${now.made.includes(r) ? 'disabled' : ''}><datalist id="b-${esc(r)}">${space.bases[r].map((b) => `<option value="${esc(b)}">`).join('')}</datalist></label>`).join('');
    }
    $('#all').disabled = !!lock || waiting; $('[value=yes]').disabled = !!lock || waiting;
    $('#says').className = `small ${wrong && !lock ? 'red' : 't2'}`;
    $('#says').textContent = lock || wrong || (waiting ? 'Checking' : MEANS[now.stage] || (names ? 'Only labels: the branch, story and pull request keep their old names.' : '') || (half ? `Its first start made a worktree in ${now.made.join(' and ')}, so that part stays as it is.` : space.name === 'personal' && !repos.length ? 'A to-do of your own. No session works on it.' : !repos.length ? 'No repo yet. It needs one before it can start.' : `${mine.join(' + ')} · ${form.attended.checked ? 'you approve the plan' : 'the plan goes straight on'}`));
  }
  async function move() { // to another space: the server says what fits there
    const mine = ++asked, to = form.space.value;
    waiting = true; wrong = ''; show();
    try { const got = await fit(to === now.fields.space ? '' : to); if (mine === asked) fill(got); } catch (e) { if (mine === asked) { form.space.value = space.name; wrong = e.message; } }
    if (mine === asked) { waiting = false; show(); }
  }
  form.addEventListener('input', (e) => {
    if (e.target.name === 'space') return;
    wrong = '';
    if (e.target.name === 'repos') { const r = e.target.value; repos = !e.target.checked ? repos.filter((x) => x.repo !== r) : review() ? [{ repo: r, base: '' }] : [...repos, { repo: r, base: '' }]; }
    if (e.target.dataset.base) repos.find((r) => r.repo === e.target.dataset.base).base = e.target.value.trim();
    show();
  });
  form.space.addEventListener('change', move);
  form.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter') return;
    if (e.metaKey || e.ctrlKey) { e.preventDefault(); form.requestSubmit($('[value=yes]')); } else if (e.target.matches('input')) e.preventDefault(); // else it would press Close
  });
  form.addEventListener('invalid', (e) => { const fold = e.target.closest('details'); if (fold) fold.open = true; }, true);

  let said = null;
  form.addEventListener('submit', async (e) => {
    if (e.submitter?.value !== 'yes') return;
    e.preventDefault();
    if (lock || waiting) return;
    const { attended, ...all } = read();
    all.autonomy = attended ? 'attended' : 'autonomous';
    all.stack = all.stack && !!all.after;
    if (!review()) all.review_pr = '';
    if (form.story.disabled || !space.tracker) all.story = was.story; else all.story ||= early ? 'create' : 'none';
    const fields = Object.fromEntries(Object.entries(all).filter(([k]) => can(k)));
    waiting = true; wrong = ''; show();
    try { said = (await save({ seen, fields })).said; box.close(); } catch (err) { wrong = err.message; }
    waiting = false; show();
  });
  fill(now); show();
  if (MEANS[now.stage]) {
    const shut = Object.keys(NAMED).filter((k) => !can(k) && (space.tracker || k !== 'story'));
    $('#fixed').hidden = !shut.length; $('#fixed').textContent = `Fixed at this stage: ${shut.map((k) => NAMED[k]).join(', ')}.`;
  }
  if (names) $('#more').open = true;
  box.returnValue = 'no'; box.showModal(); form.title.focus?.();
  return {
    see(next) {
      const c = next.cards.find((x) => x.id === id), was = lock;
      lock = !c || (early && !['inbox', 'assigned'].includes(c.state)) ? `${id} has started since you opened this. Copy what you typed, close this and open it again: most of it can still change.` : c.starting ? `${id} is starting, so it cannot be edited right now.` : '';
      if (lock !== was) show();
    },
    done: new Promise((done) => { box.onclose = () => { box.className = ''; done(said); }; }),
  };
}
