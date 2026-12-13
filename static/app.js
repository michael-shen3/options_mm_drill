// Options market-making drill: frontend. All pricing and game state live in the Python backend;
// this file renders the state it returns and sends your actions to the API.
{
const $ = id => document.getElementById(id);
const MULT = 50;

// ---------------------------------------------------------------- local-only state
let ST = null;            // last state from the server
let marks = {};           // your theo marks: key -> {v, F and atm (futures mid and ATM vol when marked)}
let lastRound = -1, lastPhase = null, clock = 0, t0 = 0;
// re-mark timer: runs from a futures move until every strike you had marked is current again.
// need = the marks that went stale with the move; end = when they were all current (null while running)
let rm = null;
let bestInfo = null;      // best score for this drill length, worked out once when the drill finishes
const O = {vols: true, nk: '3', days: '', vol: '', rounds: '', move: '3', clip: '5'};
try { Object.assign(O, JSON.parse(localStorage.getItem('mmdrill-opt') || '{}')) } catch (e) {}
// futures move every 3–10 rounds; a drill is a whole number of those blocks, up to 60 rounds
const MOVE_MIN = 3, MOVE_MAX = 10, LEN_MAX = 60;
const fitMove = v => String(Math.min(MOVE_MAX, Math.max(MOVE_MIN, Math.round(+v) || MOVE_MIN)));
const fitLen = (v, n) => v ? String(n * Math.min(Math.floor(LEN_MAX / n), Math.max(2, Math.round(+v / n)))) : '';
O.move = fitMove(O.move); O.rounds = fitLen(O.rounds, +O.move);
// fill the Total rounds list with multiples of the move interval, keeping the nearest one to `keep`
function lenOptions(n, keep) {
  let h = '<option value="">Unlimited</option>';
  for (let b = 2; b * n <= LEN_MAX; b++) h += `<option value="${b * n}">${b * n} rounds · ${b} blocks</option>`;
  $('nl').innerHTML = h; $('nl').value = fitLen(keep, n);
}
const save = () => { try { localStorage.setItem('mmdrill-opt', JSON.stringify(O)) } catch (e) {} };

// ---------------------------------------------------------------- formatting
const f = (x, d = 2) => (Math.abs(x) < .5 * 10 ** -d ? 0 : x).toFixed(d);
const sg = (x, d = 2) => (x >= .5 * 10 ** -d ? '+' : '') + f(x, d);
const usd = x => { x = Math.round(x); return (x < 0 ? '−' : x > 0 ? '+' : '') + '$' + Math.abs(x).toLocaleString('en-GB') };
const kf = v => { const a = Math.abs(v), s = v < 0 ? '−' : ''; return s + '$' + (a >= 1e6 ? (a / 1e6).toFixed(1) + 'm' : a >= 1e4 ? (a / 1e3).toFixed(0) + 'k' : a >= 1e3 ? (a / 1e3).toFixed(1) + 'k' : a.toFixed(0)) };
const pc = x => Math.round(x) > 0 ? 'pos' : Math.round(x) < 0 ? 'neg' : '';
const tfmt = x => x < 60 ? x.toFixed(1) + 's' : Math.floor(x / 60) + ':' + String(Math.floor(x % 60)).padStart(2, '0');
const esc = s => String(s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));

// ---------------------------------------------------------------- API
async function api(path, body) {
  const r = await fetch(path, {method: body ? 'POST' : 'GET', headers: {'Content-Type': 'application/json'},
    body: body ? JSON.stringify(body) : undefined, credentials: 'same-origin'});
  let j; try { j = await r.json() } catch (e) { throw new Error('The server sent an unexpected reply.') }
  if (!r.ok) throw new Error(j.error || r.statusText);
  ST = j.state; render(); return j;
}

// ---------------------------------------------------------------- render
function render() {
  let focusTi = false;
  if (ST.round !== lastRound) {               // new round (or new session)
    lastRound = ST.round;
    $('ti').value = ''; $('bi').value = ''; $('ai').value = ''; $('msg').textContent = '';
    $('cg').hidden = true; $('cgb').textContent = 'Show combo greeks'; $('cgb').setAttribute('aria-expanded', 'false');
    clearInterval(clock);
    rm = null;
    $('req').classList.remove('rev'); $('req').scrollTop = 0;
    if (ST.phase === 'quote') {
      t0 = Date.now() - (ST.elapsed || 0) * 1000;
      const need = Object.keys(marks).filter(stale);
      $('lmsg').textContent = '';
      if (need.length) rm = {t0, need, end: null};
      $('tmw').hidden = false;
      clock = setInterval(tick, 100);
      focusTi = true;
      renderLadder(true);
      checkRemark();
      tick();
    } else renderLadder(true);
  } else renderLadder(false);
  document.body.classList.toggle('nv', !O.vols);
  recordSession();
  renderTop(); renderRisk(); renderCoach(); renderPanel(); renderTr(); renderBook(); renderStats();
  if (focusTi) $('ti').focus({preventScroll: true});
  lastPhase = ST.phase;
}

// ---------------------------------------------------------------- timers
// while you re-mark, the round's quote timer waits; it starts once your marks are current
const rmSec = () => rm ? ((rm.end || Date.now()) - rm.t0) / 1000 : 0;
function tick() {
  const w = $('rmw'); w.hidden = !rm;
  $('tlbl').textContent = rm ? 'Quote time' : 'Time on this round';
  if (rm) { $('rmlab').textContent = tfmt(rmSec()) + (rm.end ? ' ✓' : ''); w.className = rm.end ? 'ok' : 'on' }
  $('tlab').textContent = tfmt(rm && !rm.end ? 0 : (Date.now() - (rm ? rm.end : t0)) / 1000);
}
const remarkDone = () => rm.need.every(k => marks[k] && !stale(k) && parity(k) !== 'pbad');
function checkRemark() {
  if (!rm || rm.end || ST.phase !== 'quote' || !remarkDone()) return;
  rm.end = Date.now(); tick();
  $('lmsg').textContent = `✓ Marks current again. Re-mark took ${tfmt(rmSec())}; your quote time starts now.`;
  showRoll();
}

function renderTop() {
  const m = ST.market, b = m.fut.b, a = m.fut.a;
  // the futures quote lives above the ladder
  const ch = m.prevF == null ? 0 : m.F - m.prevF;
  $('lfb').textContent = b ? f(b.p) : '—'; $('lfa').textContent = a ? f(a.p) : '—';
  $('lfc').textContent = moveTxt(); $('lfc').className = 'chg ' + (ch > 0 ? 'pos' : 'neg');
  $('lfz').textContent = `${b ? b.n : 0} × ${a ? a.n : 0}`;
  showRoll();
  $('kD').textContent = m.days; $('kV').textContent = f(m.atm * 100, 1); $('kR').textContent = ST.length ? `${ST.round}/${ST.length}` : ST.round; $('kS').textContent = ST.score;
  $('kH').textContent = ST.hitRate == null ? '—' : ST.hitRate + '%';
  const mv = ST.settings.move;
  $('ssum').innerHTML = `${m.rows.length} strikes · ${ST.length ? `${ST.length}-round drill (${ST.length / mv} blocks)` : 'unlimited drill'}<br>futures move every ${mv} rounds`;
  $('kT').textContent = ST.avgTime == null ? '—' : tfmt(ST.avgTime);
}

function setPL(id, x) { const e = $(id); e.textContent = usd(x); e.className = pc(x) }
function renderRisk() {
  const r = ST.risk, a = ST.attr;
  // the book strip above the ladder, with delta and vega highlighted when outside the coach's limits
  const bk = ST.book;
  $('bD').textContent = sg(r.d, 1); $('bG').textContent = sg(r.g, 2); $('bV').textContent = sg(r.v / MULT, 2); $('bVc').textContent = usd(r.v);
  $('bT').textContent = usd(r.t); setPL('bP', r.total);
  const dOut = !!(bk && bk.dOut), vOut = !!(bk && bk.vOut);
  $('bDw').classList.toggle('out', dOut); $('bDl').textContent = dOut ? `band ±${f(bk.band, 0)}` : '';
  $('bDw').title = bk ? `Hedge band ±${f(bk.band, 0)} futures (wider when long gamma, narrower when short)` : 'Hedge band ±20 futures once you have a book';
  $('bVw').classList.toggle('out', vOut); $('bVl').textContent = vOut ? `limit ${usd(bk.vegaLimit).replace('+', '')}` : '';
  setPL('rE', r.edge); setPL('rM', r.mtm);
  $('rA').textContent = !r.hasBook && !a ? 'No positions yet. Fills and futures trades build your book.'
    : a ? `Last move: futures ${a.dF >= 0 ? '▲' : '▼'} ${f(Math.abs(a.dF))}, ATM vol ${sg(a.dv, 2)} pts. Book P&L ${usd(a.dp)} = delta ${usd(a.dl)} · gamma ${usd(a.gm)} · vega ${usd(a.vg)} · skew & other ${usd(a.ot)}.`
    : 'The P&L attribution appears after the next futures move.';
  if (a && a.coach) $('rA').insertAdjacentHTML('beforeend', `<br><span class="cpi ${a.coach.tone}">${esc(a.coach.text)}</span>`);
}

// ---------------------------------------------------------------- coach
const VD = {good: 'Good', ok: 'Mixed', bad: 'Bad'};
const badge = v => v ? `<span class="vd ${v}">${VD[v]}</span>` : '';
const points = ps => `<ul class="cpl">${ps.map(p => `<li class="${p.tone}">${esc(p.text)}</li>`).join('')}</ul>`;
function renderCoach() {
  const r = ST.review;
  $('cR').innerHTML = !r ? '<p class="note" style="margin:0">The coach reviews each quote, board decision and trade after you make it.</p>'
    : `<p class="cvh">${badge(r.verdict)}${esc(r.title)}</p>` + (r.kind === 'quote'
      ? '<p class="note" style="margin:4px 0 0">The full review is in the request panel.</p>' : points(r.points));
  $('cB').innerHTML = ST.book ? points(ST.book.points) : '<p class="note" style="margin:0">No book yet. Your delta and vega are checked against fixed limits once you trade.</p>';
}
// the leg whose mark (your own number, kept in the browser) cost the most on this structure
function legMarkPoint(h) {
  let worst = null;
  for (const l of h.legs) {
    const m = marks[l.key]; if (!m) continue;
    const e = (m.v - l.theo) * l.r;
    if (!worst || Math.abs(e) > Math.abs(worst.e)) worst = {l, m, e};
  }
  if (!worst || Math.abs(worst.e) < .05 - 1e-9) return null;
  const {l, m, e} = worst;
  return {tone: 'warn', text: `Your biggest mark error was the ${l.label.replace(/^[+−]\d+ /, '')}: you had ${f(m.v)} against ${f(l.theo)}, which moved your structure value by ${sg(e)}.`};
}

// ---------------------------------------------------------------- ladder
const stale = k => { const m = marks[k]; return !!m && Math.abs(m.F - ST.market.F) > 1e-9 };
const moveTxt = () => { const m = ST.market, ch = m.prevF == null ? 0 : m.F - m.prevF; return Math.abs(ch) > 1e-9 ? (ch > 0 ? '▲ ' : '▼ ') + f(Math.abs(ch)) : '' };
// the bar above the ladder: amber with the update button while marks are stale (and until any parity boxes are
// done), green once the re-mark is finished, otherwise a plain line for trade messages
function showRoll() {
  const st = !!ST && Object.keys(marks).some(stale), q = !!ST && ST.phase === 'quote';
  $('roll').hidden = !st;
  $('lmb').className = 'lmb' + (st || (rm && !rm.end && q) ? ' warn' : rm && rm.end && q ? ' ok' : '');
  $('lmv').innerHTML = st ? `<span class="mvn">${moveTxt()}</span> Futures moved since you marked your theos` : '';
}
const posTd = n => n ? `<td class="po ${n > 0 ? 'pos' : 'neg'}">${n > 0 ? '+' : '−'}${Math.abs(n)}</td>` : '<td class="po"></td>';
// put-call parity on your own marks: C − P = F − K. In-the-money marks are yours to fill from the out-of-the-money one.
const other = k => (k[0] === 'C' ? 'P' : 'C') + k.slice(1);
const isItm = k => k[0] === 'C' ? +k.slice(1) < ST.market.F : +k.slice(1) > ST.market.F;
// an empty box asks for parity when the other side of its strike has a current mark; a filled in-the-money box
// turns green or red depending on whether it matches that mark
function parity(k) {
  const o = marks[other(k)], m = marks[k];
  if (!o || stale(other(k)) || (m && stale(k))) return null;
  if (!m) return 'par';
  if (!isItm(k)) return null;
  const fk = ST.market.F - +k.slice(1), want = k[0] === 'C' ? o.v + fk : o.v - fk;
  return Math.abs(m.v - want) <= 0.0051 ? 'pok' : 'pbad';
}
const PAR_TIP = {par: 'Fill this from your mark on the other side of this strike: C − P = F − K', pok: 'Matches put-call parity with your other mark at this strike',
  pbad: "Doesn't match put-call parity with your other mark at this strike"};
function markCls(k) {
  if (stale(k)) return {c: 'st', t: 'The futures have moved since you marked this'};
  const p = parity(k); return p ? {c: p, t: PAR_TIP[p]} : null;
}
function setMarkCls(input) {
  const k = input.dataset.k, m = markCls(k);
  input.classList.remove('st', 'par', 'pok', 'pbad'); input.removeAttribute('title');
  if (m) { input.classList.add(m.c); input.title = m.t }
  input.placeholder = m && m.c === 'par' ? 'parity' : '';
}
const myIn = (k, ic) => { const m = marks[k], c = markCls(k); return `<td class="th${ic}"><input data-k="${k}" value="${m ? m.v : ''}"${c ? ` class="${c.c}" title="${c.t}"` : ''}${c && c.c === 'par' ? ' placeholder="parity"' : ''} inputmode="decimal" autocomplete="off" spellcheck="false" aria-label="Your theo, ${k.slice(1)} ${k[0] === 'C' ? 'call' : 'put'}"></td>` };
const cell = (k, L, sd, ic) => L ? `<td class="${sd} clk${ic}" data-k="${k}" data-s="${sd}" title="${sd === 'b' ? 'Sell at' : 'Buy at'} ${f(L.p)}">${f(L.p)}<span class="sz">${L.n}</span></td>` : `<td class="${sd}${ic}">—</td>`;
function renderLadder(center) {
  const m = ST.market, F = m.F;
  $('tb').innerHTML = m.rows.map(({K, C: c, P: p}) => {
    const ic = K < F ? ' i' : '', ip = K > F ? ' i' : '';
    return `<tr${K === m.atmK ? ' class="atm"' : ''} id="k${K}"><td class="g gk${ic}">${f(c.vg)}</td><td class="g gk${ic}">${f(c.d * 100, 0)}</td><td class="g gk${ic}">${f(c.v * 100, 1)}</td>${myIn('C' + K, ic)}${cell('C' + K, c.b, 'b', ic)}${cell('C' + K, c.a, 'a', ic)}${posTd(c.pos)}<td class="k">${K}</td>${posTd(p.pos)}${cell('P' + K, p.b, 'b', ip)}${cell('P' + K, p.a, 'a', ip)}${myIn('P' + K, ip)}<td class="g gk${ip}">${f(p.v * 100, 1)}</td><td class="g gk${ip}">${f(p.d * 100, 0)}</td><td class="g gk${ip}">${f(p.vg)}</td></tr>`
  }).join('');
  const bw = $('bw'), row = $('k' + m.atmK);
  if (center && row && bw.scrollHeight > bw.clientHeight) bw.scrollTop += row.getBoundingClientRect().top - bw.getBoundingClientRect().top - bw.clientHeight / 2;
}

// ---------------------------------------------------------------- request panel
function renderPanel() {
  const setup = ST.phase === 'setup', done = ST.phase === 'done';
  $('vSet').hidden = !setup; $('vQ').hidden = setup || done; $('vDone').hidden = !done;
  if (setup || done) { $('tmw').hidden = true; if (done) renderDone(); return }
  const s = ST.cur;
  $('rn').textContent = ST.round; $('rof').textContent = ST.length ? ` of ${ST.length}` : ''; $('ty').textContent = s.t; $('sz').textContent = s.size; $('nm').textContent = s.nm;
  $('lg').innerHTML = s.legs.map(l => `<tr><td class="${l.r > 0 ? 'pb' : 'ps'}">${l.r > 0 ? 'Buy' : 'Sell'}</td><td class="n">${Math.abs(l.r)}</td><td class="n">${l.K}</td><td>${l.cp === 'C' ? 'Call' : 'Put'}</td></tr>`).join('');
  const g = s.greeks, n = s.size, u2 = x => (x < 0 ? '−' : '+') + '$' + Math.abs(x).toFixed(2);
  $('cg').innerHTML = `<table class="lg"><thead><tr><th>Combo greek</th><th class="n">Per lot</th><th class="n">× ${n} lots</th></tr></thead><tbody>
    <tr><td>Delta (futures)</td><td class="n">${sg(g.d)}</td><td class="n">${sg(g.d * n, 1)}</td></tr>
    <tr><td>Gamma (Δ per pt)</td><td class="n">${sg(g.g)}</td><td class="n">${sg(g.g * n, 2)}</td></tr>
    <tr><td>Vega (pts per vol pt)</td><td class="n">${sg(g.v / MULT, 3)}</td><td class="n">${sg(g.v / MULT * n, 2)}</td></tr>
    <tr><td>Theta (per day)</td><td class="n">${u2(g.t)}</td><td class="n">${usd(g.t * n)}</td></tr></tbody></table>`;
  const it = s.intent, be = it.be.length ? ` · BE ${it.be.map(x => f(x)).join(' / ')}` : '';
  $('it').innerHTML = `<dl class="itg"><dt>Customer</dt><dd>${esc(it.who)}</dd><dt>Buyer</dt><dd>${esc(it.buyer)}</dd><dt>Seller</dt><dd>${esc(it.seller)}</dd>
    <dt>Buyer greeks</dt><dd>${esc(it.sig)} <span class="lbl">per lot</span></dd><dt>Payoff</dt><dd>${esc(it.pay)}${be} <span class="lbl">per lot</span></dd></dl>`;
  $('ips').textContent = it.net ? `Buyer's P&L at expiry, ${n} lots, after paying theo.` : `Buyer's payoff at expiry, ${n} lots, before premium.`;
  chart('ip', {xs: it.chart.xs, mark: it.chart.mark, xlab: 'Futures', xfmt: v => String(+v.toFixed(2)),
    series: [{name: 'Buyer', c: '--s1', ys: it.chart.ys}]});
  const nw = $('nw');
  nw.hidden = !(ST.news.length && ST.phase === 'quote');
  if (!nw.hidden) nw.innerHTML = `New customer ${ST.news[0].side} on the ${esc(ST.news[0].nm)}. <button class="lk" id="nwb">Show it on the board</button>`;
  const q = ST.phase === 'quote';
  for (const i of ['ti', 'bi', 'ai', 'go']) $(i).disabled = !q;
  if (q) { $('rv').hidden = true; return }
  clearInterval(clock);
  if (ST.last) {
    const r = ST.last.rm;
    $('rmw').hidden = !r; $('tlbl').textContent = r ? 'Quote time' : 'Time on this round'; $('tlab').textContent = tfmt(ST.last.sec);
    if (r) { $('rmlab').textContent = tfmt(r.sec) + (r.done ? ' ✓' : ' unfinished'); $('rmw').className = r.done ? 'ok' : 'on' }
    reveal(ST.last);
  }
}

function reveal(h) {
  const s = ST.cur, fl = h.noise ? ' (uninformed flow)' : '';
  const res = h.side === 'buy' ? `Customer sells you ${h.size} at ${f(h.b)}${fl}.`
    : h.side === 'sell' ? `Customer buys ${h.size} from you at ${f(h.a)}${fl}.` : 'Customer passes. No trade.';
  const rows = h.legs.map(l => {
    const m = marks[l.key], mine = m ? `${f(m.v)} <span class="${Math.abs(m.v - l.theo) < .0005 ? '' : m.v > l.theo ? 'pos' : 'neg'}">(${sg(m.v - l.theo)})</span>${stale(l.key) ? ' <span class="lbl">stale</span>' : ''}` : '—';
    return `<tr><td>${l.label}</td><td class="n">${f(l.b)} / ${f(l.a)}</td><td class="n">${f(l.vol * 100, 1)}</td><td class="n">${f(l.theo)}</td><td class="n">${mine}</td><td class="n">${sg(l.contrib)}</td></tr>`
  }).join('');
  const par = h.parity ? `<p class="note">Parity check: buying the body and selling the wings is worth the wing width minus the matching call ${h.parity.kind}: ${h.parity.width} − ${f(h.parity.eq)} = ${f(h.parity.width - h.parity.eq)}.</p>` : '';
  $('rv').innerHTML = `<div class="big"><div><span class="lbl">Theo</span><b>${f(h.theo)}</b></div>${h.mt != null ? `<div><span class="lbl">Your theo (error)</span><b>${f(h.mt)} <span class="${Math.abs(h.mt - h.theo) <= .05 ? 'pos' : 'neg'}">${sg(h.mt - h.theo)}</span></b></div>` : ''}<div><span class="lbl">Your market</span><b>${f(h.b)} / ${f(h.a)}</b></div><div><span class="lbl">Mid vs theo</span><b>${sg((h.b + h.a) / 2 - h.theo)}</b></div><div><span class="lbl">Edge P&amp;L</span><b class="${pc(h.pnl)}">${usd(h.pnl)}</b></div></div>
  <p class="res">${h.ins ? '✓ Theo is inside your market. ' : '✗ Theo is outside your market. '}${res}${h.side ? ` Edge ${sg(h.edge)} × ${h.size} lots × $${MULT}.` : ''} Score +${h.sc}. Time ${tfmt(h.sec)}.${h.rm ? ` Re-mark ${tfmt(h.rm.sec)}${h.rm.done ? '' : ' (unfinished: some marks were stale or off parity when you quoted)'}.` : ''}</p>
  ${h.coach ? `<div class="cv"><p class="cvh">${badge(h.coach.verdict)}Coach: ${esc(h.coach.title)}</p>${points([...h.coach.points.slice(0, 1), ...[legMarkPoint(h)].filter(Boolean), ...h.coach.points.slice(1)])}</div>` : ''}
  <div class="scroll"><table class="lg"><thead><tr><th>Leg</th><th class="n">Screen</th><th class="n">Vol</th><th class="n">Model theo</th><th class="n">Your mark</th><th class="n">Contribution</th></tr></thead><tbody>${rows}</tbody></table></div>
  <p class="note">The legs' screen widths add up to ${f(h.sw)}; yours was ${f(h.a - h.b)} (${Math.round(h.wr * 100)}% of that). Structure delta ${sg(h.d * 100, 0)}Δ.${h.side ? ' The fill changes your book delta; trade futures above if you want to hedge it.' : ''}</p>${par}
  <button class="btn" id="nx">${ST.length && ST.round >= ST.length ? 'Finish drill' : 'Next structure'} ↵</button>`;
  $('rv').hidden = false;
  const p = $('req');
  if (!p.classList.contains('rev')) {
    p.classList.add('rev');
    p.scrollTop += $('dock').getBoundingClientRect().top - p.getBoundingClientRect().top - 8;
  }
  $('nx').onclick = nextRound;
  $('nx').focus({preventScroll: true});
}

// ---------------------------------------------------------------- end of a drill
// best scores live in this browser only, one per drill length and futures move interval
function bestScore(len, mv, score) {
  let B = {}; try { B = JSON.parse(localStorage.getItem('mmdrill-best') || '{}') } catch (e) {}
  const key = `${len}@${mv}`, prev = B[key] || null, isNew = !prev || score > prev.score;
  if (isNew) { B[key] = {score, date: new Date().toISOString().slice(0, 10)}; try { localStorage.setItem('mmdrill-best', JSON.stringify(B)) } catch (e) {} }
  return {prev, isNew};
}
// ---------------------------------------------------------------- track record
// one entry per session, in this browser only: a drill once it's finished, an unlimited session once it has 5 quotes
// (kept up to date as it goes on). Entries are keyed by the server's session id, so nothing is counted twice.
const LOG_KEY = 'mmdrill-log', LOG_MAX = 100, LOG_MIN_UNLIMITED = 5;
function loadLog() { try { const a = JSON.parse(localStorage.getItem(LOG_KEY) || '[]'); return Array.isArray(a) ? a : [] } catch (e) { return [] } }
function recordSession() {
  if (!ST.sid || !ST.quoted || ST.avgTime == null) return;
  if (ST.length ? ST.phase !== 'done' : ST.quoted < LOG_MIN_UNLIMITED) return;
  const log = loadLog(), i = log.findIndex(e => e.sid === ST.sid);
  const e = {sid: ST.sid, d: i >= 0 ? log[i].d : new Date().toISOString().slice(0, 10), len: ST.length, mv: ST.settings.move,
             nk: ST.market.rows.length, score: ST.score, q: ST.avgTime, rm: ST.remarkAvg, ins: ST.hitRate, n: ST.quoted};
  if (i >= 0) { if (JSON.stringify(log[i]) === JSON.stringify(e)) return; log[i] = e } else log.push(e);
  try { localStorage.setItem(LOG_KEY, JSON.stringify(log.slice(-LOG_MAX))) } catch (err) {}
}
const setLbl = e => `${e.len ? e.len + ' rounds' : 'unlimited'} · every ${e.mv}`;
const dayLbl = d => new Date(d + 'T12:00:00').toLocaleDateString('en-GB', {day: 'numeric', month: 'short'});
// the Drill complete line: this drill's average quote time against earlier sessions
function quoteTimeLine(m, len, mv) {
  if (m.avgTime == null) return '';
  const past = loadLog().filter(e => e.sid !== ST.sid), same = past.filter(e => e.len === len && e.mv === mv);
  const at = `${len} rounds every ${mv}`, fast = same.length ? Math.min(...same.map(e => e.q)) : null;
  let s = `Avg quote time <b>${tfmt(m.avgTime)}</b>, `;
  s += fast == null ? `your first at ${at}.` : m.avgTime < fast ? `your fastest for ${at} (was ${tfmt(fast)}).` : `against your fastest of ${tfmt(fast)} for ${at}.`;
  const last = past.slice(-5);
  if (last.length >= 2) s += ` Last ${last.length} sessions average ${tfmt(last.reduce((a, e) => a + e.q, 0) / last.length)}.`;
  return `<p class="best">${s}</p>`;
}
function renderTrack() {
  const log = loadLog(), live = ST.sid && !log.some(e => e.sid === ST.sid) && ST.quoted > 0 && ST.avgTime != null;
  const best = log.length ? log.reduce((a, e) => e.q < a.q ? e : a) : null;
  const row = (e, now) => `<tr${now ? ' class="now"' : ''}><td>${now ? 'now' : dayLbl(e.d)}</td><td>${now ? `this ${e.len ? 'drill' : 'session'} (${setLbl(e)}, ${e.n} quoted)` : setLbl(e) + (e.sid === ST.sid && ST.phase !== 'done' ? ' (live)' : '')}</td>
    <td class="n">${now && e.len ? '—' : e.score.toLocaleString('en-GB')}</td><td class="n${!now && e === best ? ' bst' : ''}">${tfmt(e.q)}</td>
    <td class="n">${e.rm == null ? '—' : tfmt(e.rm)}</td><td class="n">${e.ins == null ? '—' : e.ins + '%'}</td></tr>`;
  const cur = live ? row({len: ST.length, mv: ST.settings.move, n: ST.quoted, score: ST.score, q: ST.avgTime, rm: ST.remarkAvg, ins: ST.hitRate}, true) : '';
  $('trkB').innerHTML = cur + log.slice(-10).reverse().map(e => row(e)).join('')
    || `<tr><td colspan="6" class="note">Finish a drill, or quote ${LOG_MIN_UNLIMITED} structures in an unlimited session, to start your track record.</td></tr>`;
  // fastest average quote for each setting, most recently played first (up to four)
  const seen = new Map(); for (const e of [...log].reverse()) { const k = setLbl(e); seen.set(k, Math.min(seen.get(k) ?? Infinity, e.q)) }
  $('trkF').textContent = seen.size ? 'Fastest average quote: ' + [...seen].slice(0, 4).map(([k, q]) => `${k} — ${tfmt(q)}`).join(' · ') : '';
  const el = $('trkC'); el._log = log.slice(-20);
  if (!el._ro) { el._ro = new ResizeObserver(() => drawTrack(el)); el._ro.observe(el) }
  drawTrack(el);
}
function drawTrack(el) {
  const L = el._log || [], W = el.clientWidth;
  if (L.length < 2 || !W) { el.innerHTML = ''; return }
  const H = 170, m = {l: 40, r: 70, t: 18, b: 24}, n = L.length, q = L.map(e => e.q), rmv = L.map(e => e.rm);
  const top = Math.max(8, Math.ceil(Math.max(...q, ...rmv.filter(v => v != null)) / 4) * 4), stp = top / 4;
  const X = i => m.l + i * (W - m.l - m.r) / (n - 1), Y = v => m.t + (top - v) * (H - m.t - m.b) / top;
  const bi = q.indexOf(Math.min(...q)), first = loadLog().length - n;
  let g = '';
  for (let v = 0; v <= top + 1e-9; v += stp) g += `<line class="ax" x1="${m.l}" x2="${W - m.r}" y1="${Y(v)}" y2="${Y(v)}"/><text x="${m.l - 8}" y="${Y(v) + 4}" text-anchor="end">${+v.toFixed(1)}s</text>`;
  const every = Math.max(1, Math.ceil(n / 7));
  L.forEach((e, i) => { if (i % every === 0 || i === n - 1) g += `<text x="${X(i)}" y="${H - 6}" text-anchor="middle">#${first + i + 1}</text>` });
  // re-mark line: drawn in pieces, skipping sessions with no finished re-mark
  let d = '', pen = false; rmv.forEach((v, i) => { if (v == null) { pen = false; return } d += `${pen ? 'L' : 'M'}${X(i)},${Y(v)}`; pen = true });
  if (d) g += `<path d="${d}" fill="none" stroke="var(--s2)" stroke-width="2" stroke-dasharray="6 3"/>`;
  g += `<path d="${q.map((v, i) => `${i ? 'L' : 'M'}${X(i)},${Y(v)}`).join('')}" fill="none" stroke="var(--s1)" stroke-width="2.5"/>`;
  q.forEach((v, i) => g += `<circle cx="${X(i)}" cy="${Y(v)}" r="${i === bi ? 5 : 3}" fill="${i === bi ? 'var(--up)' : 'var(--s1)'}"><title>${dayLbl(L[i].d)} · ${setLbl(L[i])} · ${tfmt(v)}</title></circle>`);
  g += `<text x="${X(n - 1) + 10}" y="${Y(q[n - 1]) + 4}" style="fill:var(--s1)">quote</text>`;
  const lr = rmv[n - 1]; if (lr != null && Math.abs(Y(lr) - Y(q[n - 1])) > 12) g += `<text x="${X(n - 1) + 10}" y="${Y(lr) + 4}" style="fill:var(--s2)">re-mark</text>`;
  g += `<text x="${Math.min(Math.max(X(bi), m.l + 30), W - m.r - 30)}" y="${Y(q[bi]) - 10}" text-anchor="middle" style="fill:var(--up)">best ${tfmt(q[bi])}</text>`;
  el.innerHTML = `<div class="lgd2"><span><i style="background:var(--s1)"></i>Avg quote time</span>${rmv.some(v => v != null) ? '<span><i style="background:repeating-linear-gradient(90deg,var(--s2) 0 6px,transparent 6px 9px)"></i>Avg re-mark time</span>' : ''}</div>
    <svg width="${W}" height="${H}" role="img" aria-label="Average quote time over your last ${n} sessions">${g}</svg>`;
}
function renderDone() {
  const m = ST.summary, len = ST.length, mv = ST.settings.move, at = `${len} rounds with the futures moving every ${mv}`;
  if (lastPhase !== 'done' || !bestInfo) bestInfo = bestScore(len, mv, m.score);
  const {prev, isNew} = bestInfo;
  const best = isNew ? `<p class="best new">New best for ${at}!${prev ? ` Previous best ${prev.score.toLocaleString('en-GB')} on ${prev.date}.` : ' Your first drill with these settings.'}</p>`
    : `<p class="best">Your best for ${at} is ${prev.score.toLocaleString('en-GB')}${prev.date ? `, set on ${prev.date}` : ''}.</p>`;
  const v = m.verdicts, w = m.weakest;
  $('vDone').innerHTML = `<div class="lbl">${m.rounds} rounds · ${m.rounds / mv} futures blocks</div><h2>Drill complete</h2>
    <div class="big"><div><span class="lbl">Score</span><b>${m.score.toLocaleString('en-GB')}</b></div>
      <div><span class="lbl">Theo inside</span><b>${m.hitRate == null ? '—' : m.hitRate + '%'}</b></div>
      <div><span class="lbl">Avg time</span><b>${m.avgTime == null ? '—' : tfmt(m.avgTime)}</b></div></div>
    ${best}
    ${quoteTimeLine(m, len, mv)}
    <div class="big"><div><span class="lbl">Edge P&amp;L</span><b class="${pc(m.edge)}">${usd(m.edge)}</b></div>
      <div><span class="lbl">Mark-to-market</span><b class="${pc(m.mtm)}">${usd(m.mtm)}</b></div>
      <div><span class="lbl">Total P&amp;L</span><b class="${pc(m.total)}">${usd(m.total)}</b></div></div>
    <p class="note">Your open book is marked where it stands, so total P&amp;L includes it. Edge P&amp;L is your quoting on its own.</p>
    <p>Coach verdicts on your quotes: ${badge('good')}${v.good} ${badge('ok')}${v.ok} ${badge('bad')}${v.bad}</p>
    ${m.stale && m.stale.chances ? `<p>Stale board orders worth picking off: you took ${m.stale.taken} of ${m.stale.chances}${m.stale.taken ? ` for ${usd(m.stale.edge)}` : ''}.</p>` : ''}
    ${m.remark ? `<p>Re-marks after futures moves: ${m.remark.avg == null ? 'none finished' : `average ${tfmt(m.remark.avg)} over ${m.remark.done}`}${m.remark.done < m.remark.n ? `, ${m.remark.n - m.remark.done} unfinished when you quoted` : ''}.</p>` : ''}
    ${w ? `<p>Weakest structure: <b>${esc(w.t)}</b>. Your mid was off theo by ${f(w.midErr)} on average over ${w.n} quote${w.n > 1 ? 's' : ''}.</p>` : ''}
    <div class="dlb"><button class="btn" id="again">Start another drill</button><button class="b2" id="dchg">Change settings…</button></div>`;
}
$('vDone').addEventListener('click', e => {
  if (e.target.id === 'again') startSession(O).catch(err => { $('msg').textContent = err.message });
  else if (e.target.id === 'dchg') $('rs').click();
});

// ---------------------------------------------------------------- structures board
function showBoard() {
  const r = $('trl').querySelector('tr.lv'); $('vBd').scrollIntoView({behavior: 'smooth', block: 'nearest'});
  if (r) { r.scrollIntoView({behavior: 'smooth', block: 'nearest'}); r.classList.remove('flash'); void r.offsetWidth; r.classList.add('flash') }
}
const legTxt = L => L.map(l => `${l.r > 0 ? '+' : '−'}${Math.abs(l.r)} ${l.K}${l.cp}`).join(' · ');
// live customer orders come first (the server sorts them), then everything else you've quoted
function renderTr() {
  const b = $('bdg'); b.hidden = !ST.live; b.textContent = ST.live;
  $('trl').innerHTML = ST.board.length ? `<table class="tt"><thead><tr><th>Structure</th><th class="n">Your last</th><th>Customer</th><th></th></tr></thead><tbody>${ST.board.map(o => {
    const od = o.ord, it = o.intent;
    const moved = od && Math.abs(od.refF - ST.market.F) > 1e-9;
    const cust = od ? `${od.side === 'bid' ? 'Bids' : 'Offers'} <b class="m ${od.side === 'bid' ? 'cbid' : 'coff'}">${f(od.px)}</b> for ${od.size} · ${od.left > 1 ? od.left + ' rounds left' : 'last round'}`
        + `<div class="lbl${moved ? ' wf' : ''}">priced with futures at ${f(od.refF, 3).replace(/0$/, '')}${moved ? ` · now ${f(ST.market.F, 3).replace(/0$/, '')}` : ''}</div>`
        + (od.note ? `<div class="lbl">${esc(od.note)}</div>` : '')
        + (it ? `<div class="lbl">${esc(od.side === 'bid' ? it.buyer : it.seller)}${it.be.length ? ` · BE ${it.be.map(x => f(x)).join(' / ')}` : ''}</div>` : '')
      : (o.cv ? `<div class="cvh">${badge(o.cv.verdict)}${esc(o.cv.title)}</div>` : '') + (o.res ? `<div class="lbl">${esc(o.res)}</div>` : (o.cv ? '' : '<span class="lbl">—</span>'));
    const act = od ? `<span class="ob"><button class="btn" data-i="${o.i}" data-a="take">${od.side === 'bid' ? 'Sell' : 'Buy'} ${od.size} at ${f(od.px)}</button><button class="b2" data-i="${o.i}" data-a="pass">Pass</button></span>` : '';
    return `<tr${od ? ' class="lv"' : ''}><td><b>${esc(o.nm)}</b><div class="lbl">${legTxt(o.legs)} · round ${o.r}</div></td><td class="n m">${f(o.b)} / ${f(o.a)}</td><td>${cust}</td><td>${act}</td></tr>`
  }).join('')}</tbody></table>` + (ST.boardTotal > 25 ? `<p class="note">Showing the 25 most recent of ${ST.boardTotal} structures.</p>` : '')
    : '<p class="note">Nothing tracked yet. Quote a structure and it appears here, with your last market. Other customers may later bid or offer it.</p>';
}

// ---------------------------------------------------------------- book and charts
function renderBook() {
  $('pb').innerHTML = ST.positions.length ? ST.positions.map(p => `<tr><td>${p.name}</td><td class="n ${p.lots > 0 ? 'pos' : 'neg'}">${p.lots > 0 ? '+' : ''}${p.lots}</td><td class="n">${f(p.mark)}</td><td class="n">${sg(p.delta, 1)}</td><td class="n">${p.vega == null ? '—' : usd(p.vega)}</td></tr>`).join('')
    : '<tr><td colspan="5" class="note">No positions yet.</td></tr>';
  const rg = ST.riskGraph;
  chart('rg', rg ? {xs: rg.xs, mark: rg.mark, xlab: 'Futures', xfmt: v => String(+v.toFixed(2)),
    series: [{name: 'Today', c: '--s1', ys: rg.today}, {name: 'At expiry', c: '--s2', ys: rg.expiry}]}
    : {empty: 'Trade to build a book; its P&L profile shows here.'});
  const tr = ST.track;
  chart('pl', tr.length < 2 ? {empty: 'Quote a few structures to see P&L build up.'} : {xs: tr.map(t => t.r), xint: true, xlab: 'Round', xfmt: v => String(v),
    series: [{name: 'Total', c: '--s1', ys: tr.map(t => t.tot)}, {name: 'Edge', c: '--s2', ys: tr.map(t => t.edge)}, {name: 'MTM', c: '--s3', dash: true, ys: tr.map(t => t.tot - t.edge)}]});
}

function nice(a, b, n) { const r = (b - a) / n, p = 10 ** Math.floor(Math.log10(r)), s = [1, 2, 5, 10].map(k => k * p).find(k => k >= r - 1e-12), o = []; for (let v = Math.ceil(a / s - 1e-9) * s; v <= b + 1e-9; v += s) o.push(Math.abs(v) < s * 1e-6 ? 0 : v); return o }
function chart(id, sp) {
  const el = $(id); el._sp = sp;
  $(id + 'L').innerHTML = sp.xs ? sp.series.map(s => `<span><i style="background:${s.dash ? `repeating-linear-gradient(90deg,var(${s.c}) 0 6px,transparent 6px 9px)` : `var(${s.c})`}"></i>${s.name}</span>`).join('') : '';
  if (!el._ro) { el._ro = new ResizeObserver(() => draw(el)); el._ro.observe(el) }
  draw(el);
}
function draw(el) {
  const sp = el._sp, svg = el.querySelector('svg'), tip = el.querySelector('.tip'); if (!sp) return;
  const W = el.clientWidth, H = el.clientHeight; if (!W || !H) return; tip.hidden = true;
  if (!sp.xs) { svg.innerHTML = `<text x="${W / 2}" y="${H / 2}" text-anchor="middle" class="em">${sp.empty}</text>`; svg.onpointermove = svg.onpointerleave = null; return }
  const nw = W < 520, m = {l: nw ? 50 : 62, r: nw ? 70 : 90, t: 16, b: 30}, xs = sp.xs, x0 = xs[0], x1 = xs[xs.length - 1], all = sp.series.flatMap(s => s.ys);
  let y0 = Math.min(0, ...all), y1 = Math.max(0, ...all); if (y1 - y0 < 20) { y1 += 10; y0 -= 10 } const pd = (y1 - y0) * .08; y0 -= pd; y1 += pd;
  const X = v => m.l + (v - x0) / (x1 - x0) * (W - m.l - m.r), Y = v => m.t + (y1 - v) / (y1 - y0) * (H - m.t - m.b);
  const yt = nice(y0, y1, nw ? 4 : 6); let xt = nice(x0, x1, nw ? 4 : 7); if (sp.xint) xt = xt.filter(v => Number.isInteger(v));
  let o = '';
  for (const v of yt) o += `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(v)}" y2="${Y(v)}" class="${v === 0 ? 'zl' : 'gl'}"/><text x="${m.l - 8}" y="${Y(v) + 4}" text-anchor="end" class="ax">${kf(v)}</text>`;
  for (const v of xt) o += `<text x="${X(v)}" y="${H - 8}" text-anchor="middle" class="ax">${sp.xfmt(v)}</text>`;
  if (sp.mark != null) o += `<line x1="${X(sp.mark)}" x2="${X(sp.mark)}" y1="${m.t}" y2="${H - m.b}" class="mk"/><text x="${X(sp.mark) + 5}" y="${m.t + 8}" class="ax">now</text>`;
  for (const s of sp.series) o += `<path d="${s.ys.map((y, i) => (i ? 'L' : 'M') + X(xs[i]).toFixed(1) + ' ' + Y(y).toFixed(1)).join('')}" style="fill:none;stroke:var(${s.c});stroke-width:2;stroke-linejoin:round;stroke-linecap:round${s.dash ? ';stroke-dasharray:6 4' : ''}"/>`;
  const ends = sp.series.map(s => ({s, y: Y(s.ys[s.ys.length - 1])})).sort((p, q) => p.y - q.y);
  for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 16) ends[i].y = ends[i - 1].y + 16;
  for (const e of ends) o += `<text x="${W - m.r + 8}" y="${e.y + 4}" class="el">${e.s.name}</text>`;
  o += `<g class="hv" style="display:none"><line y1="${m.t}" y2="${H - m.b}" class="cx"/>${sp.series.map(s => `<circle r="4.5" style="fill:var(${s.c});stroke:var(--bg);stroke-width:2"/>`).join('')}</g><rect x="${m.l}" y="${m.t}" width="${W - m.l - m.r}" height="${H - m.t - m.b}" fill="transparent"/>`;
  svg.innerHTML = o;
  const hv = svg.querySelector('.hv'), cx = hv.querySelector('line'), dots = hv.querySelectorAll('circle');
  const hide = () => { hv.style.display = 'none'; tip.hidden = true };
  svg.onpointerleave = hide;
  svg.onpointermove = e => {
    const r = svg.getBoundingClientRect(), px = e.clientX - r.left;
    if (px < m.l - 6 || px > W - m.r + 6) { hide(); return }
    const xv = x0 + (px - m.l) / (W - m.l - m.r) * (x1 - x0); let i = 0, bd = Infinity; xs.forEach((x, j) => { const d = Math.abs(x - xv); if (d < bd) { bd = d; i = j } });
    const xp = X(xs[i]); hv.style.display = ''; cx.setAttribute('x1', xp); cx.setAttribute('x2', xp);
    sp.series.forEach((s, j) => { dots[j].setAttribute('cx', xp); dots[j].setAttribute('cy', Y(s.ys[i])) });
    tip.innerHTML = `<b>${sp.xlab} ${sp.xfmt(xs[i])}</b>` + sp.series.map(s => `<div><i style="background:var(${s.c})"></i>${s.name}<span>${usd(s.ys[i])}</span></div>`).join('');
    tip.hidden = false; const tw = tip.offsetWidth; tip.style.left = (xp + 14 + tw > W ? Math.max(0, xp - 14 - tw) : xp + 14) + 'px'; tip.style.top = m.t + 'px';
  };
}

function renderStats() {
  $('sb').innerHTML = ST.stats.length ? ST.stats.map(o => `<tr><td>${o.t}</td><td class="n">${o.n}</td><td class="n">${o.insPct}%</td><td class="n">${o.theoErr == null ? '—' : f(o.theoErr)}</td><td class="n">${f(o.midErr)}</td><td class="n">${tfmt(o.avgTime)}</td><td class="n ${pc(o.pnl)}">${usd(o.pnl)}</td></tr>`).join('')
    : '<tr><td colspan="7" class="note">Quote a structure to start the tally.</td></tr>';
  $('hb').innerHTML = ST.hist.length ? ST.hist.map(h => `<tr><td class="n">${h.r}</td><td>${esc(h.nm)}</td><td class="n">${h.market || '—'}</td><td class="n">${f(h.theo)}</td><td>${h.fill}</td><td class="n">${h.sec == null ? '—' : tfmt(h.sec)}</td><td class="n">${h.rm ? tfmt(h.rm.sec) + (h.rm.done ? '' : '*') : '—'}</td><td class="n ${h.pnl == null ? '' : pc(h.pnl)}">${h.pnl == null ? '—' : usd(h.pnl)}</td><td>${h.cv ? badge(h.cv) : '—'}</td></tr>`).join('')
    : '<tr><td colspan="9" class="note">No rounds yet.</td></tr>';
  renderTrack();
}

// ---------------------------------------------------------------- actions
const fail = (id, e) => { $(id).textContent = e.message };
async function submitQuote() {
  if (ST.phase !== 'quote') return;
  const tv = $('ti').value.trim(), b = $('bi').value.trim(), a = $('ai').value.trim();
  if (!b || !a) { $('msg').textContent = 'Enter both a bid and an offer.'; return }
  $('msg').textContent = '';
  const remark = rm ? {sec: rmSec(), done: !!rm.end} : null;
  try { await api('/api/quote', {bid: b, ask: a, theo: tv || null, remark}) } catch (e) { fail('msg', e) }
}
async function nextRound() { if (ST.phase === 'rev') try { await api('/api/next', {}) } catch (e) { fail('msg', e) } }

$('go').onclick = submitQuote;
$('go1').onclick = async () => { try { await api('/api/start', {}) } catch (e) { fail('msg', e) } };
// one clip for futures and options
const futTrade = (dir, out) => api('/api/trade/futures', {dir, lots: $('clip').value}).then(j => { $(out).textContent = j.msg }).catch(e => fail(out, e));
$('lbuy').onclick = () => futTrade(1, 'lmsg'); $('lsell').onclick = () => futTrade(-1, 'lmsg');
$('clip').value = O.clip;
$('clip').addEventListener('input', () => { O.clip = $('clip').value.trim(); save() });
$('cgb').onclick = () => { const c = $('cg'), open = c.hidden; c.hidden = !open; $('cgb').textContent = open ? 'Hide combo greeks' : 'Show combo greeks'; $('cgb').setAttribute('aria-expanded', String(open)) };
$('nw').addEventListener('click', e => { if (e.target.id === 'nwb') showBoard() });
$('trl').addEventListener('click', e => { const t = e.target.closest('button[data-i]'); if (t) api('/api/board', {i: +t.dataset.i, take: t.dataset.a === 'take'}).catch(() => {}) });

// screen trading and theo marks on the ladder
$('tb').addEventListener('click', e => {
  if (e.target.tagName === 'INPUT') return;
  const t = e.target.closest('td[data-s]');
  if (t) api('/api/trade/option', {key: t.dataset.k, side: t.dataset.s, clip: $('clip').value}).then(j => { $('lmsg').textContent = j.msg }).catch(e => fail('lmsg', e));
});
$('tb').addEventListener('input', e => {
  const t = e.target, k = t.dataset && t.dataset.k; if (!k) return;
  const v = parseFloat(t.value);
  if (t.value.trim() === '' || !isFinite(v)) delete marks[k]; else marks[k] = {v, F: ST.market.F, atm: ST.market.atm};
  setMarkCls(t);
  const o = $('tb').querySelector(`input[data-k="${other(k)}"]`); if (o) setMarkCls(o);
  showRoll(); checkRemark();
});
// roll marks forward by exactly how far theo has moved since you marked them (your own error carries over).
// In-the-money marks are cleared for you to refill by put-call parity, unless the other side of the strike has
// no mark (the futures crossed it), in which case that mark is the only one there and is rolled too.
$('roll').onclick = async () => {
  const ks = Object.keys(marks).filter(stale);
  const drop = ks.filter(k => isItm(k) && marks[other(k)]), keep = ks.filter(k => !drop.includes(k));
  try {
    const j = keep.length ? await api('/api/theo-change', {items: keep.map(k => ({key: k, F: marks[k].F, atm: marks[k].atm}))}) : null;
    const F = ST.market.F, atm = ST.market.atm;
    for (const k of keep) marks[k] = {v: Math.round((marks[k].v + j.changes[k]) * 100) / 100, F, atm};
    for (const k of drop) delete marks[k];
    $('lmsg').textContent = `Updated ${keep.length} theo${keep.length === 1 ? '' : 's'} by how far theo has moved since you marked them.`;
    renderLadder(false); showRoll();
    checkRemark();
  } catch (e) { fail('lmsg', e) }
};
$('tb').addEventListener('keydown', e => {
  const t = e.target, k = t.dataset && t.dataset.k; if (!k || !['ArrowDown', 'ArrowUp', 'Enter'].includes(e.key)) return;
  e.preventDefault(); e.stopPropagation();
  const col = [...$('tb').querySelectorAll(`input[data-k^="${k[0]}"]`)], j = col.indexOf(t) + (e.key === 'ArrowUp' ? -1 : 1);
  if (col[j]) { col[j].focus(); col[j].select() }
});

document.addEventListener('keydown', e => {
  if (e.key !== 'Enter' || e.repeat || !ST) return;
  if (ST.phase === 'quote' && ['ti', 'bi', 'ai'].includes(e.target.id)) { e.preventDefault(); submitQuote() }
  else if (ST.phase === 'rev' && (e.target.id === 'nx' || !/^(SELECT|INPUT|SUMMARY|BUTTON)$/.test(e.target.tagName))) { e.preventDefault(); nextRound() }
});

// the intent card remembers whether you collapsed it
$('itd').open = O.it !== false;
$('itd').addEventListener('toggle', () => { O.it = $('itd').open; save() });

// vols toggle (display only)
$('oV').checked = O.vols;
$('oV').onchange = e => { O.vols = e.target.checked; save(); document.body.classList.toggle('nv', !O.vols) };

// new session dialog
const dlg = $('ov');
$('nm2').onchange = () => lenOptions(+$('nm2').value, $('nl').value);
$('rs').onclick = () => { $('nm2').value = O.move; lenOptions(+O.move, O.rounds); $('nk').value = String(O.nk); $('nd').value = O.days; $('nv').value = O.vol; $('dmsg').textContent = ''; dlg.hidden = false; $('nk').focus() };
$('dNo').onclick = () => { dlg.hidden = true; $('rs').focus() };
dlg.addEventListener('keydown', e => { if (e.key === 'Escape') { e.stopPropagation(); dlg.hidden = true } else if (e.key === 'Enter') e.stopPropagation() });
dlg.addEventListener('click', e => { if (e.target === dlg) dlg.hidden = true });
async function startSession({nk, days, vol, rounds, move}) {
  marks = {}; lastRound = -1; bestInfo = null; rm = null;
  await api('/api/session', {nk, days: days || null, vol: vol || null, rounds: rounds || null, move: move || 3});
  Object.assign(O, {nk, days, vol, rounds, move}); save();
  $('lmsg').textContent = '';
  window.scrollTo(0, 0);
  const first = document.querySelector(`#k${ST.market.atmK} input[data-k^="C"]`); if (first) first.focus({preventScroll: true});
}
$('dGo').onclick = async () => {
  const o = {nk: $('nk').value, days: $('nd').value.trim(), vol: $('nv').value.trim(), rounds: $('nl').value, move: $('nm2').value};
  try { await startSession(o); dlg.hidden = true } catch (e) { $('dmsg').textContent = e.message }
};

// first load
api('/api/state').then(() => {
  if (ST.phase === 'setup') { const first = document.querySelector(`#k${ST.market.atmK} input[data-k^="C"]`); if (first) first.focus({preventScroll: true}) }
}).catch(e => { document.body.insertAdjacentHTML('afterbegin', `<p style="padding:16px;background:#ffe9e6;color:#3d0b07;margin:0">Couldn't reach the server: ${esc(e.message)}. Is <code>python app.py</code> running?</p>`) });
}
