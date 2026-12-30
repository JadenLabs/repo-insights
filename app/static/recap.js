'use strict';
/* A picture of one month or year to send to someone. It is drawn in the browser and never published anywhere. */
const PAPER = {ground: '#f3f6f8', ink: '#1d2733', ink2: '#526171', rule: '#8d9baa', other: '#a9b5c0',
  hues: ['#7a4f9e', '#1f9384', '#d9622b', '#d3a413', '#3f78c4']};
const recapState = {period: '', hide: true};
const isYear = p => p.length === 4;
const periodName = p => isYear(p) ? p : date(p + '-01').toLocaleDateString('en-US', {month: 'long', year: 'numeric'});

function recapText(r, hide) {
  const now = data.today.startsWith(r.period), top = r.repos.slice(0, 3), hidden = top.filter(x => hide && x.private).length;
  const shown = [...top.filter(x => !(hide && x.private)).map(x => bare(x.name)), ...(hidden ? [plural(hidden, 'private repo')] : [])], rest = r.repos.length - top.length;
  const list = a => new Intl.ListFormat('en-US').format(a);
  return {
    title: `${meta.user.login}, ${periodName(r.period)}${now ? ' so far' : ''}`,
    facts: `${plural(r.commits, 'commit')} on ${plural(r.days, 'day')}. ${full(r.adds)} lines of code added, ${full(r.dels)} deleted.`,
    where: `Most lines went into ${list(shown)}${rest ? `, out of ${full(r.repos.length)} repos` : ''}.`,
    langs: r.langs.length ? `Mostly ${list(r.langs.map(l => l.lang))}.` : '',
  };
}
function drawRecap(canvas, r, hide) {
  const W = 1200, M = 72, L = 150, c = canvas.getContext('2d'), t = recapText(r, hide);
  const font = (px, weight) => { c.font = `${weight} ${px}px "Public Sans", system-ui, sans-serif`; };
  const wrap = (text, width) => text.split(' ').reduce((lines, w) => {
    const next = lines.at(-1) ? lines.at(-1) + ' ' + w : w;
    c.measureText(next).width > width && lines.at(-1) ? lines.push(w) : lines[lines.length - 1] = next;
    return lines;
  }, ['']);
  // The five repos with the most lines get a color; private ones only lose their name when names are hidden
  const named = r.repos.filter(x => x.adds > 0).slice(0, 5);
  const parts = [...new Set(r.parts.map(p => p.start))].map(start => ({start, rows: r.parts.filter(p => p.start === start)}));
  const total = Math.max(1, r.adds), heights = parts.map(p => Math.max(12, sum(p.rows, 'adds') / total * 560));
  const secret = named.filter(x => hide && x.private);
  const keys = named.map((x, i) => [secret.includes(x) ? 'Private repo' + (secret.length > 1 ? ' ' + (secret.indexOf(x) + 1) : '') : bare(x.name), PAPER.hues[i]]);
  if (r.repos.length > named.length) keys.push([plural(r.repos.length - named.length, named.length ? 'other repo' : 'repo'), PAPER.other]);
  const lay = paint => {
    let y = M;
    const lines = (text, px, weight, color, lead) => {
      font(px, weight); c.fillStyle = color;
      for (const line of wrap(text, W - 2 * M)) { y += lead; if (paint) c.fillText(line, M, y); }
    };
    lines(t.title, 58, 750, PAPER.ink, 60); y += 12;
    lines(t.facts, 30, 500, PAPER.ink, 42);
    lines([t.where, t.langs].filter(Boolean).join(' '), 30, 500, PAPER.ink2, 42); y += 62;
    font(24, 550);
    let x = M;
    for (const [name, color] of keys) {
      const w = c.measureText(name).width + 46;
      if (x + w > W - M && x > M) { x = M; y += 40; }
      if (paint) { c.fillStyle = color; c.fillRect(x, y - 19, 32, 22); c.fillStyle = PAPER.ink; c.fillText(name, x + 42, y); }
      x += w + 26;
    }
    y += 34;
    let label = -99;
    parts.forEach((p, i) => {
      const h = heights[i], adds = sum(p.rows, 'adds'), own = named.map((n, k) => [k, sum(p.rows.filter(q => q.repo === n.id), 'adds')]);
      const blocks = [...own, [-1, adds - sum(own, '1')]].filter(b => b[1] > 0);
      if (paint) {
        let bx = L;
        (blocks.length ? blocks : [[-1, 1]]).forEach(([k, n], j, all) => {
          const w = n / Math.max(1, adds) * (W - M - L), last = j === all.length - 1;
          c.fillStyle = k < 0 ? PAPER.other : PAPER.hues[k];
          c.fillRect(bx, y, Math.max(1, last ? W - M - bx : w - 3), h - 3);
          bx += w;
        });
        const at = y + Math.max(17, Math.min(h / 2 + 7, 30));
        if (at - label >= 26) {
          font(22, 500); c.fillStyle = PAPER.ink2;
          c.fillText(day(p.start, isYear(r.period) ? {month: 'short'} : {month: 'short', day: 'numeric'}), M, at); label = at;
        }
      }
      y += h;
    });
    y += 18;
    lines(`Each layer is a ${isYear(r.period) ? 'month' : 'week'} with commits, newest on top. Its area is the lines added, without merges and generated files.`, 20, 500, PAPER.ink2, 28);
    return y + M - 16;
  };
  canvas.width = W; canvas.height = lay(false);  // setting the size clears the canvas
  c.fillStyle = PAPER.ground; c.fillRect(0, 0, W, canvas.height);
  lay(true);
  return `${t.title}. ${[t.facts, t.where, t.langs].filter(Boolean).join(' ')}`;
}
async function showRecap() {
  document.title = 'Recap · Repo Insights';
  if ($('.recap')) return;
  const canvas = el('canvas', {role: 'img'}), pick = el('select', {name: 'period'}), note = el('p', {role: 'status', class: 'lede'}), text = el('p', {});
  const hide = el('input', {type: 'checkbox'}), save = el('button', {type: 'button', class: 'primary'}, 'Download image');
  const copy = el('button', {type: 'button'}, 'Copy as text'), share = el('button', {type: 'button', hidden: ''}, 'Share');
  hide.checked = recapState.hide;
  let current, wanted = 0;
  const file = async () => new File([await new Promise(done => canvas.toBlob(done, 'image/png'))], `recap-${current.period}.png`, {type: 'image/png'});
  const draw = () => {
    const words = current.commits ? drawRecap(canvas, current, hide.checked) : '';
    canvas.hidden = !words; canvas.setAttribute('aria-label', words); text.textContent = words || `No commits of yours in ${periodName(current.period)}.`;
    for (const b of [save, copy, share]) b.disabled = !words;
  };
  const load = async () => {
    const mine = ++wanted;
    note.textContent = '';
    try {
      const r = await get('/api/recap?period=' + recapState.period);
      if (mine !== wanted) return;
      current = r;
      const years = [...new Set([data.today.slice(0, 4), ...r.months.map(m => m.slice(0, 4))])].filter(y => r.months.some(m => m.startsWith(y)) || y === r.period);
      pick.replaceChildren(...[['Years', years], ['Months', r.months.slice(0, 24)]].map(([label, all]) =>
        el('optgroup', {label}, all.map(p => el('option', {value: p, selected: p === r.period && ''}, periodName(p))))));
      draw();
    } catch { note.textContent = 'Couldn’t load the recap. Choose the period again to retry.'; }
  };
  pick.addEventListener('change', () => { recapState.period = pick.value; load(); });
  hide.addEventListener('change', () => { recapState.hide = hide.checked; if (current) draw(); });
  save.addEventListener('click', async () => {
    const url = URL.createObjectURL(await file());
    el('a', {href: url, download: `recap-${current.period}.png`}).click();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
    note.textContent = 'Saved to your downloads.';
  });
  copy.addEventListener('click', async () => {
    try { await navigator.clipboard.writeText(text.textContent); note.textContent = 'Copied.'; }
    catch { getSelection().selectAllChildren(text); note.textContent = 'Your browser blocked copying. The text below is selected, so you can copy it yourself.'; }
  });
  share.addEventListener('click', async () => { try { await navigator.share({files: [await file()]}); } catch { /* closed without sharing */ } });
  try { share.hidden = !navigator.canShare?.({files: [new File([''], 'a.png', {type: 'image/png'})]}); } catch { /* no sharing here */ }
  main.replaceChildren(el('div', {class: 'recap'}, el('div', {}, el('h1', {}, 'Recap'),
    el('p', {class: 'lede'}, 'A picture of your own work to send to someone. Nothing is shared until you do it yourself.')),
    el('form', {onsubmit: e => e.preventDefault()}, el('label', {}, 'Period ', pick), el('label', {class: 'check'}, hide, 'Hide private repo names')),
    el('div', {class: 'act'}, save, share, copy), note, canvas, text));
  recapState.period ||= data.today.slice(0, 4);
  load();
}
