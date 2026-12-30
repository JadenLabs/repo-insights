'use strict';
const $ = s => document.querySelector(s);
const main = $('#main'), form = $('#filters'), tip = $('#tip');
const full = n => Number(n).toLocaleString('en-US');
const short = n => Intl.NumberFormat('en-US', {notation: 'compact', maximumFractionDigits: 1}).format(n);
const compact = n => Math.abs(n) < 10000 ? full(n) : short(n);
const date = s => new Date(s + 'T12:00');
const day = (s, o = {month: 'short', day: 'numeric', year: 'numeric'}) => date(s).toLocaleDateString('en-US', o);
const near = s => day(s, s.slice(0, 4) === data.today.slice(0, 4) ? {month: 'short', day: 'numeric'} : undefined);
const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const LONG = ['Sundays', 'Mondays', 'Tuesdays', 'Wednesdays', 'Thursdays', 'Fridays', 'Saturdays'];
const hour = h => `${h % 12 || 12} ${h < 12 ? 'AM' : 'PM'}`;
const plural = (n, w) => `${full(n)} ${w}${n === 1 ? '' : 's'}`;
const pct = (a, b) => b ? Math.round(100 * a / b) + '%' : '0%';
const sum = (rows, k) => rows.reduce((a, r) => a + r[k], 0);
const bare = name => name.split('/')[1] ?? name;
const TITLES = {attention: 'Attention', activity: 'Activity', repos: 'Repos', code: 'Code', guests: 'Guests', recap: 'Recap'};
let data, meta, view = 'attention', sort = {key: 'commits', dir: -1}, showIdle = false, showAll = false, picked, drilled;
let note, said; // what was just set aside or brought back
const opened = new Set();

// All text goes in as text nodes: commit messages, titles and paths are untrusted
const SVG = new Set(['svg', 'rect', 'path', 'line', 'text', 'g', 'polyline', 'circle']);
function el(tag, attrs = {}, ...kids) {
  const e = SVG.has(tag) ? document.createElementNS('http://www.w3.org/2000/svg', tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== false && v !== null) e.setAttribute(k, v);
  }
  e.append(...kids.flat(2).filter(k => k !== null && k !== undefined && k !== false));
  return e;
}
const out = (href, ...text) => el('a', {href, target: '_blank', rel: 'noopener'}, ...text);
function hover(e, title, rows) {
  const show = ev => {
    tip.replaceChildren(el('div', {}, title), ...rows.map(([v, l]) => el('div', {}, el('b', {}, v), ' ' + l)));
    tip.hidden = false;
    const box = e.getBoundingClientRect(), t = tip.getBoundingClientRect();
    const x = ev.clientX ?? box.x + box.width / 2, y = ev.clientY ?? box.y;
    tip.style.left = Math.max(4, Math.min(x + 14, innerWidth - t.width - 4)) + 'px';
    tip.style.top = Math.max(4, y - t.height - 12) + 'px';
  };
  e.addEventListener('pointermove', show);
  e.addEventListener('pointerdown', show);
  e.addEventListener('focus', () => show({}));
  for (const n of ['pointerleave', 'blur']) e.addEventListener(n, () => { tip.hidden = true; });
  return e;
}
const section = (cls, title, lede, ...kids) => el('section', {class: cls}, el('h2', {}, title), lede && el('p', {class: 'lede'}, lede), ...kids);

function table(cols, rows, stack) {
  if (!rows.length) return el('p', {class: 'empty'}, 'Nothing in this range. Try a longer range or Commits by Everyone.');
  return el('div', {class: 'scroll'}, el('table', {class: stack && 'stack'},
    el('thead', {}, el('tr', {}, cols.map(c => el('th', {class: c.n && 'n', scope: 'col', 'aria-sort': c.sorted}, c.head ?? c.name)))),
    el('tbody', {}, rows.map(r => el('tr', {}, cols.map(c => c.skip?.(r) ? null : el('td', {class: c.n ? 'n' : c.text && 'text', colspan: c.span?.(r), 'data-label': c.label ?? c.name}, c.get(r))))))));
}
const asTable = (cols, rows) => el('details', {}, el('summary', {}, 'View as table'), el('div', {tabindex: 0}, table(cols, rows)));
const ADD = {name: 'Added', n: 1, get: r => '+' + full(r.adds)}, DEL = {name: 'Deleted', n: 1, get: r => '−' + full(r.dels)};
const COMMITS = {name: 'Commits', n: 1, get: r => full(r.commits)};
const commitLink = r => out(`https://github.com/${r.repo}/commit/${r.sha}`, r.subject || r.sha.slice(0, 7));
const COMMIT = {name: 'Commit', text: 1, get: r => [commitLink(r), el('small', {}, `${form.repo.value ? '' : bare(r.repo) + ', '}${r.author}, ${near(r.day)}`)]};
const uncounted = r => !r.adds && !r.dels, noLines = () => form.scope.value === 'all' ? 'no counted lines' : 'no code lines';
const commitTable = rows => table([COMMIT, {...ADD, span: r => uncounted(r) && 2, get: r => uncounted(r) ? el('span', {class: 'none'}, noLines()) : ADD.get(r)}, {...DEL, skip: uncounted}], rows);
const WEEK = {name: 'Week of', get: r => day(r.week)};
const pickRepo = r => el('button', {type: 'button', class: 'link', onclick: () => { openRepo(r.id); main.focus({preventScroll: true}); }}, r.name);
const hash = (v, repo) => { const q = params(); q.set('repo', repo); return `#${v}?${q}`; };
// A repo is selected exactly when its page is open; the hidden field `repo` is the one place that says which
function openRepo(id) {
  if (form.repo.value === String(id)) return;
  form.repo.value = id;
  view = id ? 'repo' : 'repos';
  showAll = false; drilled = undefined;
  load(true);
  scrollTo(0, 0);
}

const hueOf = id => data.hues.indexOf(id);
const paint = i => i < 0 ? 'var(--other)' : `var(--hue${i})`;
const swatch = i => el('svg', {width: 22, height: 16, 'aria-hidden': 'true'}, el('rect', {width: 22, height: 16, rx: 2, fill: paint(i)}));

/* ---- Signature: weeks as layers. A layer's area is its lines added. ---- */
const monthly = () => data.weekly.length > 53; // more weeks than that turn into unreadable slivers
const layerName = l => monthly() ? date(l.week).toLocaleDateString('en-US', {month: 'long', year: 'numeric'}) : 'Week of ' + near(l.week);
function layers() {
  const by = {}, key = w => monthly() ? w.slice(0, 7) : w;
  for (const r of data.strata) {
    const group = by[key(r.week)] ??= {}, sum = group[r.repo] ??= {repo: r.repo, commits: 0, adds: 0, dels: 0};
    for (const k of ['commits', 'adds', 'dels']) sum[k] += r[k];
  }
  const spans = [];
  for (const w of data.weekly) {
    const s = spans.at(-1);
    if (s && key(s.week) === key(w.week)) { s.last = w.week; for (const k of ['commits', 'adds', 'dels']) s[k] += w[k]; }
    else spans.push({...w, last: w.week});
  }
  const list = [];
  let quiet = 0;
  for (const w of spans.reverse()) {
    if (w.commits) {
      if (quiet) list.push({quiet});
      quiet = 0;
      list.push({...w, repos: Object.values(by[key(w.week)] ?? {}).sort((a, b) => b.adds - a.adds || b.commits - a.commits)});
    } else if (list.length) quiet++;
  }
  return list;
}
function strata(width, onpick) {
  const list = layers(), weeks = list.filter(l => l.week), total = sum(weeks, 'adds'), L = 62, W = width - L - 2;
  const target = Math.min(620, 90 + weeks.length * 46);
  const svg = el('svg', {class: 'strata', width, role: 'img',
    'aria-label': `${plural(weeks.length, monthly() ? 'active month' : 'active week')} drawn as layers, newest on top. Use the Newer and Older buttons to read each one.`});
  let y = 2, month = '';
  const spots = [];
  for (const l of list) {
    if (l.quiet) {
      const h = 24, mid = y + h / 2;
      const label = plural(l.quiet, monthly() ? 'quiet month' : 'quiet week'), lw = label.length * 6.4 + 16;
      svg.append(el('line', {class: 'gap', x1: L, x2: L + W, y1: mid, y2: mid}),
        el('rect', {x: L + W / 2 - lw / 2, y: mid - 9, width: lw, height: 18, fill: 'var(--ground)'}),
        el('text', {x: L + W / 2, y: mid + 4, 'text-anchor': 'middle'}, label));
      y += h;
      continue;
    }
    const h = Math.max(7, total ? l.adds / total * target : 7), g = el('g', {class: 'layer'});
    // Colored repos keep their own order; the rest share one gray block
    const parts = l.repos.filter(r => hueOf(r.repo) >= 0).sort((a, b) => hueOf(a.repo) - hueOf(b.repo)).map(r => ({hue: hueOf(r.repo), adds: r.adds}));
    parts.push({hue: -1, adds: l.adds - sum(parts, 'adds')});
    let x = 0;
    const seen = parts.filter(p => p.adds > 0 || !l.adds);
    seen.forEach((p, i) => {
      const w = l.adds ? p.adds / l.adds * W : W / seen.length, x1 = Math.max(x, x + w - (i < seen.length - 1 ? 2 : 0));
      if (x1 - x >= .5) g.append(el('rect', {x: L + x, y, width: x1 - x, height: h - 2, fill: paint(p.hue)}));
      x += w;
    });
    const m = day(l.week, {month: 'short'}), yr = l.week.slice(0, 4), last = spots.at(-1)?.labelY ?? -99, at = y + Math.max(9, Math.min(h / 2, 14) + 4);
    let labelY = last;
    if (m + yr !== month && at - last >= 15) {
      svg.append(el('text', {x: 0, y: at}, monthly() ? `${m} ’${yr.slice(2)}` : m));
      month = m + yr; labelY = at;
    }
    svg.append(g);
    spots.push({week: l.week, y0: y, y1: y + h, g, l, labelY});
    y += h;
  }
  svg.setAttribute('height', y + 2);
  const find = ev => {
    const box = svg.getBoundingClientRect(), py = ev.clientY - box.y;
    return spots.reduce((a, s) => { const d = Math.max(s.y0 - py, py - s.y1, 0); return d < a[0] ? [d, s] : a; }, [1e9, null])[1];
  };
  svg.addEventListener('pointermove', ev => { if (ev.pointerType === 'mouse') onpick(find(ev)?.week); });
  svg.addEventListener('click', ev => onpick(find(ev)?.week));
  return {svg, spots};
}
const weekCache = new Map();
function column(width) {
  const all = layers().filter(l => l.week), total = sum(all, 'adds'), top = all.reduce((a, w) => w.adds > a.adds ? w : a, {adds: -1});
  if (!sum(data.weekly, 'commits')) return section('column', 'No layers in this range', 'Nothing was committed. Try a longer range, or set Commits by to Everyone.');
  const read = el('div', {class: 'readout', 'aria-live': 'polite'});
  const {svg, spots} = strata(width, w => { if (w) { svg.classList.add('picked'); pick(w); } });
  svg.addEventListener('pointerleave', () => svg.classList.remove('picked'));
  let timer;
  function pick(w) {
    if (w === read.dataset.week) return;
    read.dataset.week = picked = w;
    const i = spots.findIndex(s => s.week === w), {l} = spots[i];
    spots.forEach(s => s.g.classList.toggle('on', s.week === w));
    const step = (text, j) => el('button', {type: 'button', disabled: !spots[j], onclick: () => {
      svg.classList.add('picked');
      pick(spots[j].week);
      const again = [...read.querySelectorAll('button')].find(b => b.textContent === text);
      (again.disabled ? read.querySelector('button:not(:disabled)') : again)?.focus();
    }}, text);
    const names = Object.fromEntries(data.repos.map(r => [r.id, r.name]));
    const list = el('ul', {}, el('li', {}, el('span', {}, 'Loading its largest commits…')));
    read.replaceChildren(
      el('header', {}, el('h3', {}, layerName(l)), step('Newer', i - 1), step('Older', i + 1)),
      el('p', {class: 'shares'}, `${plural(l.commits, 'commit')}, ${full(l.adds)} lines added, ${full(l.dels)} deleted. `,
        l.repos.length === 1 ? `All in ${bare(names[l.repos[0].repo])}.` : `Mostly ${bare(names[l.repos[0].repo])}${l.adds ? ` (${pct(l.repos[0].adds, l.adds)})` : ''}, across ${l.repos.length} repos.`), list);
    const q = params(); q.set('start', w); q.set('last', l.last);
    const key = q.toString();
    const show = rows => { if (read.dataset.week === w) list.replaceChildren(...rows.map(r => el('li', {}, commitLink(r), el('span', {}, uncounted(r) ? noLines() : `+${full(r.adds)} −${full(r.dels)}`)))); };
    clearTimeout(timer);
    if (weekCache.has(key)) return show(weekCache.get(key));
    timer = setTimeout(async () => {
      try { const rows = (await get('/api/layer?' + key)).commits; weekCache.set(key, rows); show(rows); }
      catch { list.replaceChildren(el('li', {}, el('span', {}, 'Couldn’t load the commits. Pick the layer again to retry.'))); }
    }, 140);
  }
  const shown = data.hues.filter(id => data.strata.some(r => r.repo === id));
  const others = new Set(data.strata.filter(r => hueOf(r.repo) < 0).map(r => r.repo)).size;
  const name = id => bare(data.repos.find(r => r.id === id)?.name ?? '');
  const node = section('column', total ? `${monthly() ? layerName(top) : 'The week of ' + near(top.week)} holds ${pct(top.adds, total)} of the lines added` : 'Only small changes in this range',
    `Each layer is a ${monthly() ? 'month' : 'week'} with commits, newest on top. The bigger its area, the more lines were added. The thinnest layers are drawn a little thicker so they stay visible.`,
    el('ul', {class: 'keys'}, shown.map(id => el('li', {}, swatch(hueOf(id)), name(id))), others > 0 && el('li', {}, swatch(-1), plural(others, 'other repo'))),
    read, svg, asTable([WEEK, COMMITS, ADD, DEL], [...data.weekly].reverse()));
  pick(spots.some(s => s.week === picked) ? picked : spots[0].week);
  return node;
}

/* ---- Attention ---- */
const CHIP = {new: 'New', mine: 'In progress', pr: 'Waiting', branch: 'Unfinished', issue: 'Old issue', bot: 'Bot update', open: 'Open', quiet: 'Went quiet', sync: 'Not synced'};
function ago(s) {
  const d = Math.round((date(data.today) - date(s)) / 864e5);
  return d < 1 ? 'today' : d < 14 ? plural(d, 'day') + ' ago' : d < 60 ? plural(Math.round(d / 7), 'week') + ' ago'
    : d < 730 ? plural(Math.round(d / 30.4), 'month') + ' ago' : plural(Math.floor(d / 365), 'year') + ' ago';
}
function reason(t) {
  if (t.kind === 'quiet') return [`No commits since ${near(t.updated)}, `, el('span', {}, `after ${full(t.n)} in the 12 weeks before.`)];
  if (t.kind === 'sync') return ['The last sync failed: ', el('span', {}, t.title)];
  if (t.kind === 'branch') return ['Branch ', out(t.url, t.title), ' ', el('span', {}, `has ${plural(t.n, 'commit')} and no pull request, last touched ${ago(t.updated)}`)];
  const by = t.author && t.author.toLowerCase() !== meta.user.login.toLowerCase() ? ` by ${t.author}` : '';
  return [t.kind === 'pr' ? 'Pull request ' : t.kind === 'bot' ? 'Update ' : 'Issue ', out(t.url, t.title), ' ', el('span', {}, `${by ? by.trim() + ', ' : ''}last touched ${ago(t.updated)}`)];
}
const chevron = () => el('svg', {width: 12, height: 8, viewBox: '0 0 12 8', 'aria-hidden': 'true'}, el('path', {d: 'M1 1.5l5 5 5-5', fill: 'none', stroke: 'currentColor', 'stroke-width': 2}));
function disclose(key, label, body, attrs) {
  body.hidden = !opened.has(key);
  return el('button', {type: 'button', class: 'link disclose', 'aria-expanded': String(!body.hidden), ...attrs, onclick: e => {
    body.hidden = !body.hidden;
    opened[body.hidden ? 'delete' : 'add'](key);
    e.currentTarget.setAttribute('aria-expanded', String(!body.hidden));
  }}, label, chevron());
}
const THING = {pr: 'this pull request', bot: 'this update', issue: 'this issue', branch: 'this branch', quiet: 'this notice'};
/* The clock button and the choices it opens, for one item or, without t, the whole repo */
function setAside(r, t) {
  const item = t?.key ?? '*', name = t ? (t.title ?? `${bare(r.name)} went quiet`) : `all of ${bare(r.name)}`;
  const err = el('p', {role: 'alert'});
  const choice = (days, text) => el('button', {type: 'button', onclick: async () => {
    const li = panel.closest('[data-repo]'), group = li.closest('.group'), top = group ?? li;
    const at = e => [...e.parentElement.children].filter(x => !x.matches('.note')).indexOf(e);
    const next = {repo: r.id, item, name, days, top: at(top), sub: group ? at(li) : -1,
      i: t ? [...li.querySelectorAll('[data-item]')].findIndex(x => x.dataset.item === item) : Infinity};
    const y = (t ? panel.closest('[data-item]') : li).getBoundingClientRect().top;
    await saveAside('add', {repo: r.id, item, days}, panel, err, () => { note = next; said = undefined; }, () => {
      const e = $('.note');
      scrollBy(0, e.getBoundingClientRect().top - y);
      e.querySelector('button').focus({preventScroll: true});
    });
  }}, text);
  const panel = el('div', {class: 'choices', hidden: true}, el('span', {}, `Set aside ${t ? THING[t.kind] : name}`),
    choice(7, 'Snooze 1 week'), choice(30, 'Snooze 1 month'), choice(0, 'Ignore'), err);
  const button = el('button', {type: 'button', class: 'clock', title: 'Set aside', 'aria-label': `Set aside ${name}`, 'aria-expanded': 'false', 'data-for': `${r.id} ${item}`, onclick: () => {
    const open = panel.hidden;
    document.querySelectorAll('.clock[aria-expanded="true"]').forEach(b => { b.setAttribute('aria-expanded', 'false'); b.nextElementSibling.hidden = true; });
    panel.hidden = !open;
    button.setAttribute('aria-expanded', String(open));
  }}, el('svg', {width: 16, height: 16, viewBox: '0 0 16 16', 'aria-hidden': 'true'},
    el('circle', {cx: 8, cy: 8, r: 6.5, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.5}), el('path', {d: 'M8 4.5V8l2.5 1.5', fill: 'none', stroke: 'currentColor', 'stroke-width': 1.5})));
  for (const e of [button, panel]) e.addEventListener('keydown', ev => { if (ev.key === 'Escape' && !panel.hidden) { button.click(); button.focus(); } });
  return [button, panel];
}
/* Saves, then swaps in the new list without redrawing the layers */
async function saveAside(what, body, box, err, before, after) {
  const mine = request, buttons = box.querySelectorAll('button');
  buttons.forEach(b => { b.disabled = true; });
  err.textContent = '';
  try {
    const r = await fetch(`/api/aside/${what}?${params()}`, {method: 'POST', headers: {'X-Requested-With': 'panel', 'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    if (r.status === 401) return location.reload();
    if (!r.ok) throw new Error(r.status === 404 ? 'This changed since the page loaded. Reload to see the latest.' : 'That couldn’t be saved. Try again.');
    const d = await r.json();
    if (mine !== request) return load(); // the filters changed meanwhile
    data.attention = d;
  } catch (e) {
    err.textContent = e instanceof TypeError ? 'The panel isn’t responding. Try again.' : e.message;
    buttons.forEach(b => { b.disabled = false; });
    return;
  }
  before();
  if (!$('.attention')) return;
  $('.attention').replaceWith(attention());
  after();
}
const until = s => new Date(s * 1000).toLocaleDateString('en-US', {month: 'short', day: 'numeric', ...(new Date(s * 1000).getFullYear() === date(data.today).getFullYear() ? {} : {year: 'numeric'})});
function noteLine() {
  const held = data.attention.aside.find(a => a.repo === note.repo && a.item === note.item), text = el('span', {id: 'note-text'},
    `${note.name[0].toUpperCase()}${note.name.slice(1)} is ${note.days ? `snoozed${held ? ` until ${until(held.until)}` : ''}` : 'ignored'}.`);
  const {repo, item} = note, err = el('span', {role: 'alert'});
  const li = el('li', {class: 'note'}, el('div', {}, text, ' ', el('button', {type: 'button', 'aria-describedby': 'note-text', onclick: () => {
    const y = li.getBoundingClientRect().top;
    saveAside('undo', {repo, item}, li, err, () => { note = undefined; }, () => {
      const b = document.querySelector(`[data-for="${CSS.escape(`${repo} ${item}`)}"]`), row = b?.closest(item === '*' ? '[data-repo]' : '[data-item]');
      if (!b?.offsetParent) return $('.finding').focus({preventScroll: true});
      scrollBy(0, row.getBoundingClientRect().top - y);
      b.focus({preventScroll: true});
    });
  }}, 'Undo'), ' ', err));
  return li;
}
/* The note takes the place of what was set aside: inside the repo if it is still there, otherwise as its own row */
function withNote(rows, at, draw) {
  const lis = rows.map(draw);
  if (note && at >= 0 && rows[at]?.id !== note.repo) lis.splice(at, 0, noteLine());
  else if (note && at >= 0) {
    const items = lis[at].querySelectorAll('[data-item]'), next = items[note.i];
    if (next) next.before(noteLine()); else items[items.length - 1].after(noteLine());
  }
  return lis;
}
function entry(r, one, plain) {
  const all = (one ? r.todo : r.todo.filter(t => t.state !== 'open')).map(t => el('li', {'data-item': t.key ?? 'sync'}, el('div', {}, reason(t)), t.key && setAside(r, t)));
  const rest = !one && all.length > 3 && el('ul', {}, all.slice(3));
  return el('li', {'data-repo': r.id}, !plain && el('span', {class: 'chip ' + r.state}, CHIP[r.state]),
    el('div', {}, el('div', {class: 'repo'}, one ? out('https://github.com/' + r.name, r.name) : pickRepo(r), r.todo.some(t => t.key) && setAside(r)),
      el('ul', {}, rest ? all.slice(0, 3) : all),
      rest && [disclose('repo ' + r.id, `and ${all.length - 3} more`, rest, {'aria-label': `and ${all.length - 3} more in ${bare(r.name)}`}), rest]));
}
/* Bot updates are routine, so repos with nothing else share one row */
function entries(repos, one) {
  const bots = one ? [] : repos.filter(r => r.todo.every(t => t.state === 'bot' || t.state === 'open'));
  if (bots.length < 2) return repos;
  return repos.flatMap(r => r === bots[0] ? {bots} : bots.includes(r) ? [] : r);
}
function botGroup(bots) {
  const items = bots.flatMap(r => r.todo.filter(t => t.state === 'bot')), last = items.map(t => t.updated).sort().at(-1);
  const list = el('ul', {}, withNote(bots, note?.sub, r => entry(r, false, true)));
  return el('li', {class: 'group'}, el('span', {class: 'chip bot'}, CHIP.bot),
    el('div', {}, disclose('bots', `${bots.length} repos have bot updates`, list), el('p', {}, `${plural(items.length, 'update')}, the latest touched ${ago(last)}`), list));
}
function heldList(held) {
  if (!held.length && !said) return null;
  const err = el('p', {class: 'said', role: 'status', tabindex: -1}, said);
  const list = el('ul', {}, held.map((h, i) => {
    const name = h.item === '*' ? `All of ${bare(h.name)}` : h.title;
    const li = el('li', {}, el('div', {}, h.url ? out(h.url, name) : name, el('small', {}, `${h.name}. ${h.until ? `Back on ${until(h.until)}` : 'Ignored until you bring it back'}.`)),
      el('button', {type: 'button', 'aria-label': `Bring back ${name}, ${h.name}`, onclick: () => {
        const y = li.getBoundingClientRect().top;
        saveAside('undo', {repo: h.repo, item: h.item}, list, err, () => { note = undefined; said = `${name} in ${bare(h.name)} is no longer set aside.`; }, () => {
          const left = document.querySelectorAll('.held li'), next = left[Math.min(i, left.length - 1)], to = next ?? $('.said');
          scrollBy(0, to.getBoundingClientRect().top - y);
          (next?.querySelector('button') ?? to).focus({preventScroll: true});
        });
      }}, 'Bring back'));
    return li;
  }));
  return el('div', {class: 'held'}, held.length > 0 && [disclose('held', `${held.length} set aside`, list), list], err);
}
function attention() {
  const a = data.attention, n = a.repos.filter(r => r.due).length, LIMIT = innerWidth > 760 ? 8 : 5;
  const count = k => a.repos.filter(r => r.todo.some(t => t.state === k)).length;
  const bits = [[count('new'), 'with new work from someone else'], [count('pr'), 'with a waiting pull request'], [count('branch'), 'with an unfinished branch'], [count('issue'), 'with an old issue'], [count('bot'), 'with updates offered by a bot'], [count('quiet'), 'that went quiet']]
    .filter(([c]) => c).map(([c, t]) => `${c} ${t}`);
  const one = form.repo.value && data.repos[0];
  const title = one ? (n ? `${bare(one.name)} needs attention` : `Nothing needs attention in ${bare(one.name)}`)
    : n ? `${plural(n, 'repo')} need${n === 1 ? 's' : ''} attention` : 'Nothing needs attention';
  const list = entries(a.repos, one), rows = showAll ? list : list.slice(0, LIMIT);
  const w = data.weekly.at(-1), before = data.weekly.slice(0, -1).filter(x => x.commits).map(x => x.commits).sort((x, y) => x - y);
  const typical = before[Math.floor(before.length / 2)];
  const thisWeek = data.strata.filter(r => r.week === w.week);
  return el('section', {class: 'attention'},
    el(view === 'repo' ? 'h2' : 'h1', {class: 'finding', tabindex: -1}, title),  // a repo page has its own h1
    !one && el('p', {class: 'lede'}, n ? new Intl.ListFormat('en-US').format(bits) + '.' : `Checked ${plural(a.checked, 'repo')}.`),
    el('details', {class: 'rules'}, el('summary', {}, 'How this is counted'), el('p', {},
      `New work from other people, pull requests and branches untouched for ${a.days.pr} days, issues for ${a.days.issue}, and busy repos that stopped. `,
      count('mine') > 0 && 'Your own fresh pull requests are listed but not counted. ', 'Archived repos are left out. ',
      one ? 'Range, Commits by, Branches and Lines don’t change this list.' : 'Owner and Repo filter this list. Range, Commits by, Branches and Lines don’t.')),
    el('button', {type: 'button', class: 'link jump', onclick: () => {
      const h = $('.column h2');
      h.tabIndex = -1;
      h.focus({preventScroll: true});
      h.scrollIntoView();
    }}, 'Jump to the layers chart', chevron()),
    (rows.length > 0 || note) && el('ul', {class: 'todo', id: 'todo'}, withNote(rows, note?.sub >= 0 && opened.has('bots') && rows.some(r => r.bots) ? -1 : note?.top, r => r.bots ? botGroup(r.bots) : entry(r, one))),
    list.length > LIMIT && el('button', {type: 'button', class: 'more', 'aria-expanded': String(showAll), onclick: () => { showAll = !showAll; render(); $('.more').focus(); }},
      showAll ? 'Show fewer' : `Show all ${a.repos.length} repos`),
    heldList(a.aside),
    section('this-week', w.commits ? `This week: ${plural(w.commits, 'commit')} in ${plural(thisWeek.length, 'repo')}` : 'No commits yet this week',
      [w.commits ? `${full(w.adds)} lines added and ${full(w.dels)} deleted since Sunday. ` : '',
        typical ? `An active week in this range usually has about ${plural(typical, 'commit')}. ` : '',
        data.streak > 1 ? `Current streak: ${plural(data.streak, 'day')}.` : ''].join('') || null));
}

/* ---- Activity charts ---- */
function niceStep(max, count) {
  const raw = Math.max(max, 1) / count, p = 10 ** Math.floor(Math.log10(raw));
  return Math.max(1, [1, 2, 2.5, 5, 10].map(m => m * p).find(s => s >= raw && Number.isInteger(s)) ?? 10 * p);
}
// Weekly columns; `down` is drawn below the baseline on the same scale
function columns(rows, up, down, describe, width) {
  const L = 46, R = 4, T = 10, B = 24, H = down ? 280 : 220;
  const maxUp = Math.max(...rows.map(up)), maxDown = down ? Math.max(...rows.map(down)) : 0;
  const step = niceStep(maxUp + maxDown, 5);
  const hi = Math.max(1, Math.ceil(maxUp / step)) * step, lo = Math.ceil(maxDown / step) * step;
  const y = v => T + (hi - v) / (hi + lo) * (H - T - B);
  const slot = (width - L - R) / rows.length, bw = Math.min(24, Math.max(1, slot - (slot > 4 ? 2 : .5)));
  const svg = el('svg', {width, height: H, role: 'group', 'aria-label': 'Weekly chart. The table below has every value.'});
  for (let v = -lo; v <= hi; v += step) svg.append(
    el('line', {class: v ? 'grid' : 'axis', x1: L, x2: width - R, y1: y(v), y2: y(v)}),
    el('text', {x: L - 6, y: y(v) + 4, 'text-anchor': 'end'}, hi >= 10000 || lo >= 10000 ? short(Math.abs(v)) : full(Math.abs(v))));
  const every = Math.ceil(rows.length / Math.max(2, Math.floor((width - L) / 90)));
  const bar = (x, v, sign, cls) => {
    if (!v) return null;
    const h = Math.max(1, Math.abs(y(v) - y(0))), r = Math.min(3, bw / 2, h), s = -sign;
    return el('path', {class: cls, d: `M${x},${y(0)}v${s * (h - r)}q0,${s * r} ${r},${s * r}h${bw - 2 * r}q${r},0 ${r},${-s * r}v${-s * (h - r)}z`});
  };
  rows.forEach((r, i) => {
    const x0 = L + i * slot, x = x0 + (slot - bw) / 2;
    for (const b of [bar(x, up(r), 1, down ? 'add' : 'plain'), down && bar(x, down(r), -1, 'del')]) if (b) svg.append(b);
    if (i % every === 0 && x0 + 60 < width) svg.append(el('text', {x: x0, y: H - 6}, day(r.week, rows.length > 60 ? {month: 'short', year: 'numeric'} : {month: 'short', day: 'numeric'})));
    svg.append(hover(el('rect', {class: 'hit', 'data-at': r.week, x: x0, y: T, width: slot, height: H - T - B}), 'Week of ' + day(r.week), describe(r)));
  });
  return svg;
}
// Quantile levels, so one huge day doesn't wash out the rest
function levels(values) {
  const s = values.filter(Boolean).sort((a, b) => a - b), q = p => s[Math.floor(p * (s.length - 1))];
  const cuts = [q(.25), q(.5), q(.8)];
  return v => !v ? 0 : 1 + cuts.filter(c => v > c).length;
}
const ramp = () => el('ul', {class: 'keys'}, el('li', {}, 'Fewer',
  el('svg', {width: 78, height: 14, 'aria-hidden': 'true'}, [0, 1, 2, 3, 4].map(i => el('rect', {class: 'h' + i, x: i * 16, width: 14, height: 14, rx: 2}))), 'More commits'));
function calendar(width) {
  const rows = data.calendar, by = Object.fromEntries(rows.map(r => [r.day, r])), lvl = levels(rows.map(r => r.commits));
  const end = date(data.today), d = new Date(end), L = 34, S = Math.max(14, Math.min(24, (width - L) / 53)), T = 20;
  d.setDate(d.getDate() - d.getDay() - 52 * 7);
  const svg = el('svg', {width: L + 53 * S, height: T + 7 * S, role: 'img', 'aria-label': 'Commits per day. The table below has every value.'});
  [1, 3, 5].forEach(i => svg.append(el('text', {x: 0, y: T + i * S + S / 2 + 3}, DAYS[i])));
  for (let i = 0, month = -1; d <= end; i++, d.setDate(d.getDate() + 1)) {
    const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
    const w = Math.floor(i / 7), r = by[key] ?? {commits: 0, adds: 0, dels: 0};
    if (i % 7 === 0 && d.getMonth() !== month && w < 51) {
      if (month !== -1 || d.getDate() < 15) svg.append(el('text', {x: L + w * S, y: 12}, d.toLocaleDateString('en-US', {month: 'short'})));
      month = d.getMonth();
    }
    svg.append(hover(el('rect', {class: `cell h${lvl(r.commits)}`, 'data-at': key, x: L + w * S, y: T + (i % 7) * S, width: S - 2, height: S - 2, rx: 2}),
      day(key, {weekday: 'short', month: 'short', day: 'numeric', year: 'numeric'}),
      [[full(r.commits), r.commits === 1 ? 'commit' : 'commits'], ['+' + full(r.adds), 'added'], ['−' + full(r.dels), 'deleted']]));
  }
  return svg;
}
function punch(width) {
  const by = {}, lvl = levels(data.punch.map(r => r.n)), L = 34, S = Math.min(28, (width - L) / 24);
  data.punch.forEach(r => { by[r.dow + '-' + r.hour] = r.n; });
  const svg = el('svg', {width: L + 24 * S, height: 7 * S + 20, role: 'img', 'aria-label': 'Commits by weekday and hour. The table below has every value.'});
  DAYS.forEach((name, d) => {
    svg.append(el('text', {x: 0, y: d * S + S / 2 + 4}, name));
    for (let h = 0; h < 24; h++) {
      const n = by[d + '-' + h] ?? 0;
      svg.append(hover(el('rect', {class: `cell h${lvl(n)}`, x: L + h * S, y: d * S, width: S - 2, height: S - 2, rx: 2}),
        `${name}, ${hour(h)} to ${hour((h + 1) % 24)}`, [[full(n), n === 1 ? 'commit' : 'commits']]));
    }
  });
  for (let h = 0; h < 24; h += 6) svg.append(el('text', {x: L + h * S, y: 7 * S + 15}, hour(h)));
  return svg;
}
/* Selecting a week or day in a chart lists its commits below it. The chart is one tab stop:
   arrow keys choose, Enter opens. `drilled` keeps the list open through a redraw. */
function drill(chart, label, svg, rows, unit) {
  const daily = unit === 'day', by = new Map(rows.map(r => [r[unit], r])), hits = [...svg.querySelectorAll('[data-at]')];
  const at = i => hits[i].dataset.at, row = i => by.get(at(i)) ?? {commits: 0, adds: 0, dels: 0};
  const name = i => daily ? day(at(i), {weekday: 'long', month: 'short', day: 'numeric', year: 'numeric'}) : 'Week of ' + near(at(i));
  const next = (i, dir) => { do i += dir; while (hits[i] && !row(i).commits); return i; };  // skips periods without commits
  let cursor = hits.length - 1, timer;
  const title = el('h3', {'aria-live': 'polite'}), text = el('p', {class: 'shares', 'aria-live': 'polite'}), list = el('div');
  const step = (word, dir) => el('button', {type: 'button', onclick: () => {
    show(next(cursor, dir));
    const b = dir > 0 ? newer : older;
    (b.disabled ? dir > 0 ? older : newer : b).focus();
  }}, word);
  const newer = step('Newer', 1), older = step('Older', -1);
  const close = () => { clearTimeout(timer); drilled = undefined; box.hidden = true; svg.classList.remove('picked'); svg.focus({preventScroll: true}); };
  const box = el('div', {class: 'readout drill', role: 'group', 'aria-label': 'Commits of the selected ' + unit, hidden: '', onkeydown: e => { if (e.key === 'Escape') close(); }},
    el('header', {}, title, newer, older, el('button', {type: 'button', onclick: close}, 'Close')), text, list);
  function mark(i) {
    hits[cursor].classList.remove('on');
    hits[cursor = i].classList.add('on');
    svg.setAttribute('aria-valuenow', i);
    svg.setAttribute('aria-valuetext', `${name(i)}, ${plural(row(i).commits, 'commit')}`);
  }
  function show(i, limit = 20) {
    const r = row(i), mine = drilled = {chart, at: at(i)};
    mark(i);
    svg.classList.add('picked');
    box.hidden = false;
    newer.disabled = !hits[next(i, 1)]; older.disabled = !hits[next(i, -1)];
    title.textContent = `${name(i)}: ${r.commits ? plural(r.commits, 'commit') : 'no commits'}`;
    text.textContent = r.commits ? `${full(r.adds)} lines added, ${full(r.dels)} deleted.` : 'Newer and Older skip to one that has some.';
    clearTimeout(timer);
    if (!r.commits) return list.replaceChildren();
    const q = params();
    for (const [k, v] of Object.entries({start: at(i), last: at(i), unit, limit})) q.set(k, v);
    const key = q.toString();
    const put = d => {
      if (drilled !== mine) return;
      const left = d.total - d.commits.length, all = Math.min(d.total, 200);
      list.replaceChildren(commitTable(d.commits), ...[left > 0 && el('p', {class: 'rest'}, `These are the ${full(d.commits.length)} largest of ${full(d.total)}. `,
        limit < all && el('button', {type: 'button', onclick: () => { show(i, all); title.tabIndex = -1; title.focus({preventScroll: true}); }}, all < d.total ? `Show the ${all} largest` : `Show all ${all}`))].filter(Boolean));
    };
    if (weekCache.has(key)) return put(weekCache.get(key));
    list.replaceChildren(el('p', {class: 'empty'}, 'Loading its commits…'));
    timer = setTimeout(async () => {
      try { const d = await get('/api/layer?' + key); weekCache.set(key, d); put(d); }
      catch { if (drilled === mine) list.replaceChildren(el('p', {class: 'empty'}, 'Couldn’t load the commits. ', el('button', {type: 'button', onclick: () => show(i, limit)}, 'Try again'))); }
    }, 140);
  }
  const aim = () => { hits[cursor].scrollIntoView({block: 'nearest', inline: 'nearest'}); hits[cursor].dispatchEvent(new Event('focus')); };
  svg.classList.add('choose');
  for (const [k, v] of Object.entries({tabindex: 0, role: 'slider', 'aria-label': `${label}. Arrow keys choose a ${unit}, Enter lists its commits.`, 'aria-valuemin': 0, 'aria-valuemax': hits.length - 1})) svg.setAttribute(k, v);
  svg.addEventListener('focus', () => { if (svg.matches(':focus-visible')) aim(); });
  svg.addEventListener('blur', () => { tip.hidden = true; });
  svg.addEventListener('click', e => {
    const far = h => { const b = h.getBoundingClientRect(); return Math.hypot(e.clientX - b.x - b.width / 2, e.clientY - b.y - b.height / 2); };
    show(hits.includes(e.target) ? hits.indexOf(e.target) : hits.map(far).reduce((a, d, i, all) => d < all[a] ? i : a, 0));
    tip.hidden = true;
    const below = box.getBoundingClientRect().top + 180 - innerHeight;
    if (below > 0) scrollBy(0, below);
  });
  svg.addEventListener('keydown', e => {
    if (e.altKey || e.ctrlKey || e.metaKey) return;
    const by = {ArrowLeft: daily ? -7 : -1, ArrowRight: daily ? 7 : 1, ArrowUp: daily ? -1 : 1, ArrowDown: daily ? 1 : -1, Home: -1e4, End: 1e4}[e.key];
    if (e.key === 'Escape' && !box.hidden) close();
    else if (e.key === 'Enter' || e.key === ' ') { show(cursor); tip.hidden = true; }
    else if (by) {
      const i = Math.max(0, Math.min(hits.length - 1, cursor + by));
      box.hidden ? mark(i) : show(i);
      aim();
    } else return;
    e.preventDefault();
  });
  const again = drilled?.chart === chart ? hits.findIndex(h => h.dataset.at === drilled.at) : -1;
  if (again >= 0) show(again); else { mark(cursor); if (drilled?.chart === chart) drilled = undefined; }
  return box;
}
function change(k) {
  if (!data.prev) return '';
  const n = plural(data.weekly.length, 'week'), p = data.prev[k], c = sum(data.weekly, k), d = Math.round(100 * (c - p) / p);
  return !p ? ` None in the ${n} before.` : d === 0 ? ` About the same as the ${n} before.`
    : c > 3 * p ? ` That is ${(c / p).toFixed(1)} times the ${n} before (${full(p)}).` : ` ${Math.abs(d)}% ${d > 0 ? 'more' : 'fewer'} than in the ${n} before (${full(p)}).`;
}
// The sections by name: the Activity tab shows all of them, a repo's page picks its own order
function activity(fullW, half) {
  const w = data.weekly, commits = sum(w, 'commits'), adds = sum(w, 'adds'), dels = sum(w, 'dels'), newest = [...w].reverse();
  if (!commits) return {none: section('', 'No commits in this range', 'Try a longer range, or set Commits by to Everyone.')};
  const busiest = w.reduce((a, x) => x.commits > a.commits ? x : a), idle = w.filter(x => !x.commits).length;
  const dow = DAYS.map((_, d) => sum(data.punch.filter(p => p.dow === d), 'n')), topDay = dow.indexOf(Math.max(...dow));
  const hrs = Array.from({length: 24}, (_, h) => sum(data.punch.filter(p => p.hour === h), 'n'));
  const span = hrs.map((_, h) => [0, 1, 2, 3].reduce((a, i) => a + hrs[(h + i) % 24], 0)), from = span.indexOf(Math.max(...span));
  const me = data.people[0], one = !!form.repo.value;
  const lineChart = columns(w, r => r.adds, r => r.dels, r => [['+' + full(r.adds), 'added'], ['−' + full(r.dels), 'deleted'], [full(r.commits), r.commits === 1 ? 'commit' : 'commits']], fullW);
  const commitChart = columns(w, r => r.commits, null, r => [[full(r.commits), r.commits === 1 ? 'commit' : 'commits']], half), dayChart = calendar(fullW);
  return {
    lines: section('', `${compact(adds)} lines added, ${compact(dels)} deleted`,
      `${compact(Math.round(adds / w.length))} lines added in an average week.${change('adds')} Select a week to see its commits.`,
      el('ul', {class: 'keys'}, [['add', 'Added'], ['del', 'Deleted']].map(([c, t]) => el('li', {}, el('svg', {width: 14, height: 14, 'aria-hidden': 'true'}, el('rect', {class: c, width: 14, height: 14, rx: 2})), t))),
      lineChart, drill('lines', 'Lines per week', lineChart, w, 'week'),
      asTable([WEEK, ADD, DEL, {name: 'Net', n: 1, get: r => full(r.adds - r.dels)}, COMMITS], newest)),
    commits: section('half', `${plural(commits, 'commit')}, busiest in the week of ${near(busiest.week)}`,
      `${idle ? `${idle} of ${plural(w.length, 'week')} had none.` : 'Every week had at least one.'}${change('commits')} Select a week to see its commits.`,
      commitChart, drill('commits', 'Commits per week', commitChart, w, 'week'), asTable([WEEK, COMMITS], newest)),
    hours: section('half', `Most often ${hour(from)} to ${hour((from + 4) % 24)}, and on ${LONG[topDay]}`,
      `Those four hours hold ${pct(span[from], commits)} of commits. Times are in each author’s own time zone.`, ramp(), punch(half),
      asTable([{name: 'Weekday', get: r => DAYS[r.dow]}, {name: 'Hour', get: r => hour(r.hour)}, {name: 'Commits', n: 1, get: r => full(r.n)}], [...data.punch].sort((a, b) => b.n - a.n))),
    days: section('', `${plural(data.active_days, 'active day')}, longest streak ${plural(data.longest, 'day')}`,
      `${data.streak ? `Current streak: ${plural(data.streak, 'day')}. ` : ''}The heading covers the selected range; the calendar always shows the last 53 weeks. Select a day to see its commits.`, ramp(),
      el('div', {class: 'scroll', 'data-end': 1}, dayChart), drill('days', 'Commits per day', dayChart, data.calendar, 'day'), asTable([{name: 'Day', get: r => day(r.day)}, COMMITS, ADD, DEL], [...data.calendar].reverse())),
    largest: section('half', 'Largest commits', 'One big import can explain a whole week.', commitTable(data.largest)),
    latest: section('half', 'Latest commits', 'Newest first.', commitTable(data.recent.slice(0, 10))),
    people: form.who.value === 'me' ? section('', one ? `You made ${plural(me.commits, 'commit')} here` : `You worked in ${plural(me.repos, 'repo')}`,
      `${one ? '' : plural(me.commits, 'commit') + ' with '}${full(me.adds)} lines added and ${full(me.dels)} deleted, the last on ${near(me.last)}. Set Commits by to Everyone to see the people you work with.`)
      : section('', `${plural(data.people.length, 'contributor')}${data.people.length === 15 ? ' or more' : ''} in this range`,
        'By author name as recorded in git. Lines show volume, not effort or quality.',
        table([{name: 'Author', text: 1, get: r => r.name}, COMMITS, ADD, DEL, !one && {name: 'Repos', n: 1, get: r => full(r.repos)}, {name: 'Last commit', n: 1, get: r => near(r.last)}].filter(Boolean), data.people, true)),
  };
}

/* ---- Repos ---- */
const NOTE = {fork: 'fork, not counted', excluded: 'excluded', empty: 'empty', error: 'sync failed', pending: 'waiting for sync', gone: 'no longer on GitHub'};
function spark(r) {
  const v = r.spark, max = Math.max(...v), W = 104, H = 24, i = hueOf(r.id);
  if (!max) return el('span', {class: 'empty'}, 'none');
  const p = v.map((n, k) => `${v.length > 1 ? k * (W - 2) / (v.length - 1) + 1 : W / 2},${H - 2 - n / max * (H - 4)}`);
  return el('svg', {width: W, height: H, viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: 'none', role: 'img', 'aria-label': `Commits per week, at most ${max}`},
    el('polyline', {points: p.join(' '), fill: 'none', stroke: i < 0 ? 'var(--axis)' : `var(--hue${i})`, 'stroke-width': 2, 'stroke-linejoin': 'round', 'vector-effect': 'non-scaling-stroke'}));
}
const arrow = down => el('svg', {width: 9, height: 7, viewBox: '0 0 9 7', 'aria-hidden': 'true'}, el('path', {d: down ? 'M0 0h9L4.5 7z' : 'M0 7h9L4.5 0z', fill: 'currentColor'}));
function repoTable() {
  const num = (name, key) => ({name, key, n: 1, get: r => full(r[key])});
  const cols = [
    {name: 'Repo', key: 'name', text: 1, get: r => [pickRepo(r), el('div', {}, [r.private && 'private', r.archived && 'archived', NOTE[r.status]].filter(Boolean).map(t => el('span', {class: 'tag'}, t)))]},
    {name: 'Commits per week', label: 'Weekly', get: spark}, {...COMMITS, key: 'commits'}, {...ADD, key: 'adds'}, {...DEL, key: 'dels'},
    num('Lines now', 'lines'), num('Open issues', 'issues'), num('Open PRs', 'prs'), num('Merged PRs', 'merged_prs'), num('Stars', 'stars'),
    {name: 'Last push', key: 'pushed_at', n: 1, get: r => r.pushed_at ? near(r.pushed_at.slice(0, 10)) : 'never'},
  ];
  const by = (key, dir) => { sort = {key, dir}; $('#repos').replaceChildren(...repoTable()); };
  for (const c of cols) if (c.key) {
    const on = sort.key === c.key, dir = on ? -sort.dir : c.key === 'name' ? 1 : -1;
    c.sorted = on ? (sort.dir < 0 ? 'descending' : 'ascending') : undefined;
    c.head = el('button', {type: 'button', 'data-key': c.key, onclick: () => { by(c.key, dir); $(`#repos [data-key=${c.key}]`).focus(); }}, c.name, on && arrow(sort.dir < 0));
  }
  const active = data.repos.filter(r => r.commits), idle = data.repos.length - active.length;
  const {key, dir} = sort, v = r => r[key] ?? '';
  const cmp = (a, b) => typeof v(a) === 'string' ? v(a).localeCompare(v(b)) : v(a) - v(b);
  const shown = [...(showIdle || !active.length ? data.repos : active)].sort((a, b) => dir * cmp(a, b) || (b.pushed_at ?? '').localeCompare(a.pushed_at ?? ''));
  const phoneSort = el('label', {class: 'phone-sort'}, 'Sort by ', el('select', {onchange: e => { by(e.target.value, e.target.value === 'name' ? 1 : -1); $('.phone-sort select').focus(); }},
    cols.filter(c => c.key).map(c => el('option', {value: c.key, selected: c.key === key && ''}, c.name))));
  return [phoneSort, table(cols, shown, true),
    idle > 0 && active.length > 0 && el('button', {type: 'button', class: 'more', 'aria-expanded': String(showIdle), onclick: () => { showIdle = !showIdle; $('#repos').replaceChildren(...repoTable()); $('.more').focus(); }},
      `${showIdle ? 'Hide' : 'Show'} ${plural(idle, 'repo')} without commits in this range`)].filter(Boolean);
}
function repos() {
  const active = data.repos.filter(r => r.commits).sort((a, b) => b.commits - a.commits), total = sum(active, 'commits');
  const top = active.slice(0, 2), t = data.traffic;
  return [
    section('', !active.length ? 'No repo had commits in this range' : active.length === 1 ? `All ${plural(total, 'commit')} went into ${bare(active[0].name)}`
      : `${bare(top[0].name)} and ${bare(top[1].name)} took ${pct(sum(top, 'commits'), total)} of commits`,
      `${active.length} of ${plural(data.repos.length, 'repo')} had commits. Select one to open its page.`, el('div', {id: 'repos'}, repoTable())),
    t && section('', t.length ? `${bare(t[0].repo)} drew the most views on GitHub` : 'No GitHub traffic saved for this range',
      'GitHub deletes traffic after 14 days; this panel keeps it from its first sync on. Clones include this panel’s own syncs. Repos you can’t push to have no traffic data.',
      t.length > 0 && table([{name: 'Repo', text: 1, get: r => pickRepo({id: r.id, name: r.repo})}, {name: 'Views', n: 1, get: r => full(r.views)}, {name: 'Clones', n: 1, get: r => full(r.clones)}, {name: 'Since', n: 1, get: r => near(r.since)}], t)),
  ].filter(Boolean);
}

/* ---- One repo ---- */
const STATUS = {fork: 'This is a fork, and forks aren’t counted.', excluded: 'This repo is excluded in the panel’s settings, so it isn’t counted.', empty: 'This repo has no commits on GitHub yet.',
  pending: 'This repo is waiting for its first sync.', limit: 'This repo is over the limit of 50 repos or 1 GB, so it isn’t counted.', error: 'The last sync failed, so newer work may be missing.',
  gone: 'This repo is no longer on GitHub, or this panel lost access to it. These are the last numbers saved.'};
function repoPage(cw, half, side) {
  const r = data.repos[0], back = el('a', {href: hash('repos', '')}, 'All repos');
  if (!r) return [el('div', {class: 'repo-head'}, el('h1', {}, 'This repo can’t be shown'),
    el('p', {class: 'lede'}, 'It may have been deleted, or GitHub doesn’t list you as its collaborator.'), el('p', {class: 'ways'}, back))];
  const facts = [[r.lines, 'line'], [r.stars, 'star'], [r.issues, 'open issue'], [r.prs, 'open pull request'], [r.merged_prs, 'merged pull request']].filter(([n]) => n).map(([n, w]) => plural(n, w));
  const t = data.traffic?.[0];
  const head = el('div', {class: 'repo-head'}, el('h1', {}, bare(r.name)),
    el('div', {}, [r.private && 'private', r.archived && 'archived', NOTE[r.status]].filter(Boolean).map(x => el('span', {class: 'tag'}, x))),
    STATUS[r.status] && el('p', {class: 'lede'}, STATUS[r.status]),
    el('p', {class: 'lede'}, `${facts.length ? new Intl.ListFormat('en-US').format(facts) + ' now. ' : ''}Last push: ${r.pushed_at ? near(r.pushed_at.slice(0, 10)) : 'never'}. `,
      t && `${plural(t.views, 'view')} and ${plural(t.clones, 'clone')} on GitHub since ${near(t.since)}, this panel’s own syncs included.`),
    el('p', {class: 'ways'}, back, r.status !== 'gone' && out('https://github.com/' + r.name, 'Open on GitHub')));
  const a = activity(cw, half), c = code(cw, half);
  if (a.none && STATUS[r.status] && !['error', 'gone'].includes(r.status)) return [head];
  return [head, attention(), column(side), ...(a.none ? [c.size] : [a.lines, a.commits, a.hours, a.days, c.files, c.size, c.langs, a.latest, a.largest, a.people])];
}

/* ---- Code ---- */
const encoded = s => s.split('/').map(encodeURIComponent).join('/');
// A file that isn't on the default branch now, or may not be, still has a history page there
const fileLink = f => f.branch ? out(`https://github.com/${f.repo}/${f.here ? 'blob' : 'commits'}/${encoded(f.branch)}/${encoded(f.path)}`, f.path) : f.path;
const fileNote = f => [!form.repo.value && bare(f.repo), f.here === false && `not on ${f.branch} now, links to its history`].filter(Boolean).join(', ');
function hbars(rows, width) {
  const top = rows.slice(0, 9), rest = rows.slice(9);
  if (rest.length) top.push({lang: `Other (${rest.length})`, lines: sum(rest, 'lines'), files: sum(rest, 'files')});
  const total = sum(rows, 'lines'), L = 98, R = 58, H = 30, max = Math.max(1, ...top.map(r => r.lines));
  const svg = el('svg', {width, height: top.length * H, role: 'img', 'aria-label': 'Lines by language. The table below has every value.'});
  top.forEach((r, i) => {
    const w = Math.max(3, (width - L - R) * r.lines / max), y = i * H + 6;
    svg.append(el('text', {x: 0, y: y + 13}, r.lang), el('path', {class: 'plain', d: `M${L},${y}h${w - 3}q3,0 3,3v12q0,3 -3,3h${-(w - 3)}z`}),
      el('text', {x: L + w + 7, y: y + 13}, compact(r.lines)),
      hover(el('rect', {class: 'hit', x: 0, y: i * H, width, height: H}), r.lang, [[full(r.lines), 'lines'], [(100 * r.lines / total).toFixed(1) + '%', 'of all lines'], [full(r.files), r.files === 1 ? 'file' : 'files']]));
  });
  return svg;
}
function code(fullW, half) {
  const s = data.size, total = sum(s, 'lines'), l = data.langs, f = data.files;
  return {
    size: section('half', total ? `${compact(total)} lines today, ${pct(s[0].lines, total)} of them ${s[0].lang}` : 'No code on the default branch',
      'What is on default branches right now, by all authors.', total > 0 && hbars(s, half),
      total > 0 && asTable([{name: 'Language', get: r => r.lang}, {name: 'Lines', n: 1, get: r => full(r.lines)}, {name: 'Files', n: 1, get: r => full(r.files)}], s)),
    langs: section('half', l.length ? `Recent work was mostly ${l[0].lang}` : 'No lines changed in this range', 'Lines changed in the selected range.',
      l.length > 0 && table([{name: 'Language', get: r => r.lang}, ADD, DEL], l.slice(0, 10))),
    files: section('', f.length ? `${f[0].path.split('/').pop()} changes most often` : 'No files changed in this range',
      'Files touched by the most commits. One that keeps changing may be doing too much.',
      f.length > 0 && table([{name: 'File', text: 1, get: r => [fileLink(r), fileNote(r) && el('small', {}, fileNote(r))]}, COMMITS, ADD, DEL], f, true)),
  };
}

/* ---- Page ---- */
/* ---- Guests (owner only) ---- */
function guestList() {
  const name = el('input', {id: 'guest', autocomplete: 'off', autocapitalize: 'none', spellcheck: 'false', required: '', maxlength: 80, 'aria-describedby': 'guest-note'});
  const add = el('button', {class: 'primary'}, 'Add guest'), note = el('p', {id: 'guest-note', role: 'status'}), list = el('div');
  const say = (text, bad) => { note.textContent = text; note.className = bad ? 'bad' : ''; };
  const show = rows => list.replaceChildren(el('h2', {}, rows.length ? `${plural(rows.length, 'guest')} can sign in` : 'Only you can sign in'),
    rows.length ? el('ul', {class: 'people'}, rows.map(g => el('li', {},
      el('div', {}, el('a', {href: `https://github.com/${g.login}`}, g.login),
        el('small', {}, `${g.repos ? `Sees ${g.repos} of your repos` : 'Sees none of your repos'}. ${g.seen ? 'Last signed in ' + new Date(g.seen * 1000).toLocaleDateString('en-US', {month: 'short', day: 'numeric', year: 'numeric'}) : 'Hasn’t signed in yet'}.`)),
      el('button', {type: 'button', 'aria-label': `Remove ${g.login}`, onclick: () => confirm(`Remove ${g.login}? They lose access right away, and repos only they shared are deleted from this server.`)
        && send('remove', {id: g.id}, `${g.login} was removed.`)}, 'Remove'))))
      : el('p', {class: 'empty'}, 'Add a GitHub username to let someone in.'));
  async function send(what, body, done) {
    add.disabled = true;
    try {
      const r = await fetch('/api/guests/' + what, {method: 'POST', headers: {'X-Requested-With': 'panel', 'Content-Type': 'application/json'}, body: JSON.stringify(body)});
      if (r.status === 401) return location.reload();
      const d = await r.json();
      if (!r.ok) throw new Error(d.error);
      show(d); say(done);
      if (what === 'add') name.value = '';
    } catch (e) { say(e instanceof TypeError ? 'The panel isn’t responding. Try again.' : e.message, true); }
    add.disabled = false;
    name.focus();
  }
  get('/api/guests').then(show, () => say('Couldn’t load the guest list. Reload the page.', true));
  return el('div', {class: 'guests'}, el('h1', {}, 'Guests'),
    el('p', {class: 'lede'}, 'Guests sign in with GitHub. They see only repos where GitHub lists them as a collaborator, plus any they add themselves. You don’t see what they add.'),
    el('form', {onsubmit: e => { e.preventDefault(); const who = name.value.trim(); if (who) send('add', {login: who}, `${who} can now sign in.`); }},
      el('label', {for: 'guest'}, 'GitHub username'), el('div', {}, name, add), note), list);
}
function render() {
  if (!data || data.repo !== form.repo.value && !['guests', 'recap'].includes(view)) return;  // numbers for another repo: a load is on its way
  form.hidden = view === 'guests' || view === 'recap';
  if (view === 'recap') return showRecap();
  if (view === 'guests') {
    document.title = 'Guests · Repo Insights';
    if (!$('.guests')) main.replaceChildren(guestList());  // keep what is being typed
    return;
  }
  const cw = main.clientWidth - parseFloat(getComputedStyle(main).paddingLeft) * 2, two = innerWidth > 1100;
  const half = two ? (cw - 40) / 2 : cw, side = two ? (cw - 440) / 12 * 5 + 160 : cw;
  const body = {attention: () => [attention(), column(side)], activity: () => Object.values(activity(cw, half)), repos: () => repos(),
    code: () => Object.values(code(cw, half)), repo: () => repoPage(cw, half, side)}[view]();
  if (!['attention', 'repo'].includes(view)) body.unshift(el('h1', {}, TITLES[view]));
  tip.hidden = true;
  if (view === 'activity') body[0] = el('div', {class: 'title'}, body[0], el('a', {class: 'button', href: '#recap'}, 'Make a recap to share'));
  main.replaceChildren(el('div', {class: 'view'}, body));
  main.querySelectorAll('[data-end]').forEach(e => { e.scrollLeft = e.scrollWidth; });
  document.title = `${view === 'repo' ? bare(data.repos[0]?.name ?? 'Repo not found') : TITLES[view]} · Repo Insights`;
  $('#caveat').textContent = form.branches.value === 'all' ? 'All branches can count squash-merged work twice.' : '';
}
const params = () => new URLSearchParams(new FormData(form));
async function get(url) {
  const r = await fetch(url);
  if (r.status === 401) { location.reload(); throw new Error('signed out'); }
  if (!r.ok) throw new Error('HTTP ' + r.status);
  return r.json();
}
function links() {
  document.querySelectorAll('nav a, .brand').forEach(a => {
    const v = a.getAttribute('href').slice(1).split('?')[0];
    a.setAttribute('href', hash(v, ''));  // the tabs cover all repos
    if (a.closest('nav')) v === ({repo: 'repos', recap: 'activity'}[view] ?? view) ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current');
  });
  fillRepos();
  $('#summary').textContent = [repoName(), ...['weeks', 'who'].map(n => form[n].selectedOptions[0].text)].join(', ');
}
const nothingYet = () => !meta.repos.some(r => !['pending', 'limit'].includes(r.status));
/* A guest's first visit: nothing is shared yet, or the first repos are on their way */
function welcome() {
  const busy = meta.sync.running, p = (...t) => el('p', {}, ...t);
  main.classList.remove('loading');
  main.replaceChildren(el('div', {class: 'welcome'}, busy ? [
    el('h1', {}, 'Reading your repos'), p('The first numbers show up here within a few minutes. You can close this page and come back.')]
  : [el('h1', {}, meta.connected ? 'No repos to show yet' : 'Add your repos'),
    p(meta.connect ? (meta.connected ? 'The repos you shared are empty, forks or over the limit. Choose others on GitHub.' : 'Pick the repos you want to see on GitHub. Access is read-only, and you can take it back there at any time.')
      : 'No repo here lists you as a collaborator, and adding your own isn’t switched on yet.'),
    meta.connect && el('a', {class: 'button primary', href: meta.connect}, 'Choose repos on GitHub'),
    meta.connect && el('ul', {},
      el('li', {}, 'This server keeps a copy of each repo you add, private ones included. Its owner runs the server, so only add code you’re fine storing here.'),
      el('li', {}, 'Other people see a repo here only if GitHub lists them as its collaborator.'),
      el('li', {}, 'Copies are deleted within about an hour of you removing access, or after 30 days without signing in.'),
      el('li', {}, 'Up to 50 repos and 1 GB per person, most recently pushed first. Forks are left out.'))].filter(Boolean)));
}
const KEEP = ['weeks', 'who', 'branches', 'scope'];  // Owner and Repo start fresh, so nothing is hidden by surprise
function remember() {
  try { localStorage.filters = JSON.stringify(Object.fromEntries(KEEP.map(k => [k, form[k].value]))); } catch { /* storage is off */ }
}
function recall() {
  try {
    const kept = JSON.parse(localStorage.filters ?? '{}');
    for (const k of KEEP) if ([...form[k].options].some(o => o.value === kept[k])) form[k].value = kept[k];
  } catch { /* storage is off or damaged */ }
}
let request = 0, blank, backTo;
/* load(true) adds a history entry, so Back returns to where the visitor was */
async function load(push) {
  blank = nothingYet();
  form.hidden = blank || view === 'guests' || view === 'recap';
  if (blank && view !== 'guests') return welcome();
  const mine = ++request, q = params();
  if (push === true) {
    history.replaceState({y: scrollY}, '');
    history.pushState(null, '', `#${view}?${q}`);
  } else history.replaceState(history.state, '', `#${view}?${q}`);
  links();
  main.classList.add('loading');
  note = said = undefined;
  try {
    const d = await get('/api/insights?' + q);
    if (mine !== request) return;
    data = d;
    data.repo = q.get('repo');
    render();
    if (backTo !== undefined) { scrollTo(0, backTo); backTo = undefined; }
  } catch (e) {
    if (mine === request) main.replaceChildren(el('p', {class: 'empty', role: 'alert'}, `Couldn’t load insights (${e.message}). `, el('button', {type: 'button', onclick: () => load()}, 'Try again')));
  }
  if (mine === request) main.classList.remove('loading');
}
function route() {
  const [v, q] = location.hash.slice(1).split('?');
  note = said = undefined;
  const asked = new URLSearchParams(q ?? ''), was = form.repo.value, id = asked.get('repo') ?? '';
  form.repo.value = v !== 'guests' && /^\d{1,15}$/.test(id) ? id : '';
  view = form.repo.value ? 'repo' : v === 'repo' ? 'repos' : TITLES[v] && (v !== 'guests' || meta?.user.owner) ? v : 'attention';
  let changed = form.repo.value !== was;
  asked.forEach((val, k) => {
    const s = form[k];
    if (s?.tagName === 'SELECT' && s.value !== val && [...s.options].some(o => o.value === val)) { s.value = val; changed = true; }
  });
  return changed;
}
addEventListener('hashchange', () => {
  const y = history.state?.y ?? 0, changed = route();
  drilled = undefined;
  links();
  if (changed || data?.repo !== form.repo.value) { backTo = y; load(); }
  else { history.replaceState(history.state, '', hash(view, form.repo.value)); render(); scrollTo(0, y); }
});
function options(select, first, items) {
  const keep = select.value;
  select.replaceChildren(el('option', {value: ''}, first), ...items.map(([v, t]) => el('option', {value: v}, t)));
  select.value = keep;
  if (select.selectedIndex < 0) select.value = '';
}
/* ---- Repo search: a combobox. What is typed only filters; choosing sets form.repo ---- */
const find = $('#find'), found = $('#found');
let choices = [], active = -1;
const repoName = () => form.repo.value ? meta.repos.find(r => String(r.id) === form.repo.value)?.name ?? 'Repo not found' : 'All repos';
const fillRepos = () => { if (found.hidden) find.value = repoName(); };
function point(i) {
  active = i;
  [...found.children].forEach((o, n) => o.setAttribute('aria-selected', String(n === i)));
  if (i < 0) return find.removeAttribute('aria-activedescendant');
  find.setAttribute('aria-activedescendant', found.children[i].id);
  found.children[i].scrollIntoView({block: 'nearest'});
}
function search(typed) {
  if (!meta) return;
  const q = typed.trim().toLowerCase(), all = {id: '', name: 'All repos'};
  const has = r => r.name.toLowerCase().includes(q), starts = r => bare(r.name).toLowerCase().startsWith(q);
  const hits = meta.repos.filter(r => !['fork', 'excluded', 'limit'].includes(r.status) && (!form.owner.value || r.owner === form.owner.value) && has(r))
    .sort((a, b) => starts(b) - starts(a));
  choices = has(all) ? [all, ...hits] : hits;
  found.replaceChildren(...choices.map((r, i) => el('li', {role: 'option', id: 'found-' + i, 'aria-current': String(r.id) === form.repo.value && 'true', onclick: () => { choose(i); find.blur(); }},
    r.id && el('span', {}, r.name.split('/')[0] + '/'), bare(r.name))),
    ...(choices.length ? [] : [el('li', {role: 'option', 'aria-disabled': 'true'}, `No repo${form.owner.value ? ' of ' + form.owner.value : ''} matches “${typed.trim()}”`)]));
  found.hidden = false;
  find.setAttribute('aria-expanded', 'true');
  $('#matches').textContent = plural(hits.length, 'repo') + (q ? ' found' : '');
  found.scrollTop = 0;
  point(!q || !choices.length ? -1 : hits.length && choices[0] === all ? 1 : 0);
}
function shut() {
  found.hidden = true;
  find.setAttribute('aria-expanded', 'false');
  $('#matches').textContent = '';
  point(-1);
  fillRepos();
}
function choose(i) {
  const {id} = choices[i];
  shut();
  openRepo(id);
}
find.addEventListener('focus', () => find.select());
find.addEventListener('click', () => { if (found.hidden) { find.select(); search(''); } });
find.addEventListener('input', () => search(find.value));
find.addEventListener('change', e => e.stopPropagation());  // unfinished text is not a filter
find.addEventListener('blur', shut);
found.addEventListener('mousedown', e => e.preventDefault());  // keeps focus, so the list stays open until the click
find.addEventListener('keydown', e => {
  const n = choices.length, shown = !found.hidden;
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
    if (!shown) search('');
    if (choices.length) point(e.key === 'ArrowDown' ? (active + 1) % choices.length : (active <= 0 ? choices.length : active) - 1);
  } else if (e.key === 'Enter') { if (shown && active >= 0 && n) choose(active); else if (!shown) search(''); }
  else if (e.key === 'Escape' && shown) { shut(); find.select(); }
  else return;
  e.preventDefault();
});
let doneSeen = -10, wasRunning;
async function poll() {
  let wait = 60000;
  try {
    meta = await get('/api/meta');
    const s = meta.sync, failed = meta.repos.filter(r => r.status === 'error');
    options(form.owner, 'All owners', [...new Set(meta.repos.map(r => r.owner))].sort().map(o => [o, o]));
    fillRepos();
    $('#sync').textContent = s.running ? `Syncing ${s.done} of ${s.total || '…'}` : s.error ? 'Sync failed: ' + s.error
      : (meta.synced_at ? 'Synced ' + new Date(meta.synced_at * 1000).toLocaleString('en-US', {month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit'}) : 'Not synced yet')
        + (failed.length ? `, ${plural(failed.length, 'repo')} failed` : '');
    $('#sync').classList.toggle('bad', !!s.error || failed.length > 0);
    $('#guest-tab').hidden = $('#refresh').hidden = !meta.user.owner;
    $('#refresh').disabled = s.running;
    $('#refresh').textContent = s.running ? 'Syncing…' : 'Sync now';
    $('#logout').hidden = !!meta.user.local;
    const over = meta.skipped + meta.repos.filter(r => r.status === 'limit').length;
    $('#access').replaceChildren(...[over && `${plural(over, 'repo')} left out: over the limit of 50 repos or 1 GB. `,
      meta.connect && meta.repos.length && el('a', {href: meta.connect}, 'Choose which repos to share'),
      meta.can_set_up && el('a', {href: '/setup'}, 'Let others add their repos')].filter(Boolean));
    if (s.running) wait = 3000;
    // Fill in during the first sync; afterwards reload only when a sync ends
    if (wasRunning === undefined) { recall(); if (!meta.user.commits) form.who.value = 'all'; route(); fillRepos(); route(); load(); }
    else if (nothingYet() !== blank || (wasRunning && !s.running) || (s.running && !meta.synced_at && s.done >= doneSeen + 10)) { doneSeen = s.done; weekCache.clear(); load(); }
    wasRunning = s.running;
  } catch {
    $('#sync').textContent = 'Not responding, retrying…'; $('#sync').classList.add('bad'); wait = 5000;
    if (!data) main.replaceChildren(el('p', {class: 'empty', role: 'alert'}, 'The panel isn’t responding. Trying again every few seconds.'));
  }
  clearTimeout(poll.t);
  poll.t = setTimeout(poll, wait);
}
form.addEventListener('submit', e => e.preventDefault());
form.addEventListener('change', e => { if (e.target.name === 'owner') { form.repo.value = ''; fillRepos(); }
  showAll = false;
  opened.clear();
  remember();
  const left = view === 'repo' && !form.repo.value;
  if (left) { view = 'repos'; scrollTo(0, 0); }
  load(left);
});
$('#toggle').addEventListener('click', e => { const b = e.currentTarget; b.setAttribute('aria-expanded', String(b.getAttribute('aria-expanded') !== 'true')); });
$('#refresh').addEventListener('click', async () => {
  $('#refresh').disabled = true;
  try { await fetch('/api/sync', {method: 'POST', headers: {'X-Requested-With': 'panel'}}); } catch { /* poll reports it */ }
  setTimeout(poll, 500);
});
$('#logout').addEventListener('click', async () => {
  await fetch('/auth/logout', {method: 'POST', headers: {'X-Requested-With': 'panel'}});
  location.reload();
});
let resize, lastWidth = innerWidth;
addEventListener('resize', () => { if (innerWidth === lastWidth) return; lastWidth = innerWidth; clearTimeout(resize); resize = setTimeout(render, 150); });
document.fonts?.ready.then(() => data && render());
poll();
