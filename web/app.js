/* Civic Sentinel dashboard. No build step and no third-party requests beyond the configured map tiles: Chart.js and Leaflet are served
   from /static/vendor. Everything shown comes from the API, which enforces permissions; this file only hides what the server would refuse.
   All dynamic text goes through fmt.esc before reaching innerHTML. */
(() => {
'use strict';
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const S = {
  token: null, user: null, perms: [], meta: {}, tax: null, days: '7', dateFrom: '', dateTo: '', data: 'live', page: 'overview', charts: {}, map: null, mapLayer: null, wardLayer: null, tiles: false,
  overview: null, sources: null, gazetteer: null, returnFocus: null,
  explorer: { page: 1, size: 50, rendered: false },
  geo: { rendered: false, data: null, sort: 'count' },
  trends: { days: 28 },
  alerts: { rendered: false, status: 'open', kind: '' },
  reports: { rendered: false, period: 'weekly', current: null },
  annotation: { rendered: false, set: null, task: null },
  admin: { rendered: false },
};

const SENTIMENTS = ['positive', 'negative', 'neutral', 'mixed', 'uncertain'];
const INTENTS = ['complaint', 'suggestion', 'appreciation', 'question', 'general', 'other'];
const LANGS = { gu: 'Gujarati', hi: 'Hindi', en: 'English', mixed: 'Code-mixed', unknown: 'Unknown' };
const REVIEW = ['pending', 'relevant', 'irrelevant', 'needs_verification', 'corrected', 'excluded'];
const FLAGS = ['duplicate', 'misleading', 'low_quality'];
const PALETTE = ['#2f6fed', '#f28c28', '#2aa15a', '#e04b4b', '#8b5cf6', '#0ea5b7', '#c9a227', '#e0529b', '#7b8794', '#4f8a8b', '#a0522d'];
const SEVERITY_WORDS = ['none', 'minor', 'moderate', 'serious', 'critical'];

// ---------- helpers ----------
const fmt = {
  esc: s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])),
  n: x => (x == null || isNaN(Number(x))) ? '–' : Number(x).toLocaleString('en-IN'),
  pct: (x, d = 0) => (x == null || isNaN(Number(x))) ? '–' : (Number(x) * 100).toFixed(d) + '%',
  p: x => fmt.pct(x, 0),
  num: (x, d = 2) => (x == null || isNaN(Number(x))) ? '–' : Number(x).toFixed(d),
  date: s => { if (!s) return '–'; const d = new Date(s); return isNaN(d) ? String(s) : d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }); },
  dt: s => { if (!s) return '–'; const d = new Date(s); return isNaN(d) ? String(s) : d.toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }); },
  trunc: (s, n = 140) => { s = String(s == null ? '' : s); return s.length > n ? s.slice(0, n - 1) + '…' : s; },
  delta: x => {
    if (x == null || isNaN(Number(x))) return '<span class="muted">–</span>';
    const v = Number(x); const cls = v > 0 ? 'up' : v < 0 ? 'down' : ''; const sign = v > 0 ? '▲' : v < 0 ? '▼' : '•';
    return `<span class="delta ${cls}">${sign} ${Math.abs(v).toFixed(0)}%</span>`;
  },
};
const label = s => (s == null || s === '') ? '–' : String(s).replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
const sum = arr => (arr || []).reduce((a, b) => a + (Number(b) || 0), 0);
const cssVar = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const errBox = e => `<div class="err" role="alert">${fmt.esc(e && e.message ? e.message : e)}</div>`;
const empty = (msg = 'No data in window') => `<div class="empty">${fmt.esc(msg)}</div>`;
const card = (title, body, note = '', cls = '') => `<div class="card ${cls}"><h3>${fmt.esc(title)}</h3>${body}${note ? `<div class="note">${note}</div>` : ''}</div>`;
const kpi = (l, v, d) => `<div class="kpi"><div class="l">${fmt.esc(l)}</div><div class="v">${v}</div><div class="d">${d}</div></div>`;
const safeUrl = u => /^https?:\/\//i.test(String(u || '')) ? String(u) : null;
const sentBadge = (s, p) => s ? `<span class="badge s-${fmt.esc(s)}">${label(s)}</span>${p != null ? ` <span class="muted small">${fmt.p(p)}</span>` : ''}` : '<span class="muted">–</span>';
const sevBadge = s => `<span class="badge sev-${fmt.esc(String(s || 'low').toLowerCase())}">${label(s || 'low')}</span>`;
const reviewBadge = s => `<span class="badge rs-${fmt.esc(s || 'pending')}">${label(s || 'pending')}</span>`;
const pill = (ok, text) => `<span class="pill ${ok ? 'ok' : 'bad'}"><span class="dot"></span>${fmt.esc(text)}</span>`;
const opts = (list, labeller = label, selected = '') => list.map(v => `<option value="${fmt.esc(v)}" ${v === selected ? 'selected' : ''}>${fmt.esc(labeller(v))}</option>`).join('');
const catList = (withNotCivic = true) => Object.keys((S.tax && S.tax.categories) || {}).filter(c => withNotCivic || c !== 'not_civic');
const issueList = cat => Object.keys(((S.tax && S.tax.issue_types) || {})[cat] || {});
const allIssues = () => Array.from(new Set(Object.values((S.tax && S.tax.issue_types) || {}).flatMap(o => Object.keys(o)))).sort();
const contentTypes = () => Object.keys((S.tax && S.tax.content_types) || {});
const deptNames = () => Object.keys((S.tax && S.tax.departments) || {});
const dataTable = (headers, rows) => `<details class="data-table"><summary>Data table</summary><div class="table-wrap"><table><thead><tr>${headers.map(h => `<th>${fmt.esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${r.map(c => `<td>${fmt.esc(c)}</td>`).join('')}</tr>`).join('')}</tbody></table></div></details>`;

let toastTimer = null;
function toast(msg, kind = '') {
  const t = $('#toast'); t.textContent = msg; t.className = 'toast ' + kind; t.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.hidden = true; }, 4500);
}

function can(perm) { return S.perms.includes(perm); }
function canAny(list) { return String(list).split(',').some(can); }
function applyRoles(root = document) { $$('[data-perm]', root).forEach(el => { el.hidden = !canAny(el.dataset.perm); }); }

function winQ(extra = {}) {
  const p = new URLSearchParams();
  if (S.days === 'custom') { if (S.dateFrom) p.set('date_from', S.dateFrom); if (S.dateTo) p.set('date_to', S.dateTo); if (!S.dateFrom && !S.dateTo) p.set('days', '7'); } else p.set('days', S.days);
  p.set('data', S.data);
  Object.entries(extra).forEach(([k, v]) => { if (v !== '' && v != null) p.set(k, v); });
  return p;
}
const winLabel = () => S.days === 'custom' ? `${S.dateFrom || 'start'} to ${S.dateTo || 'today'}` : `last ${S.days} day${S.days === '1' ? '' : 's'}`;

// ---------- api ----------
async function api(path, o = {}) {
  const headers = Object.assign({}, o.headers || {});
  if (S.token) headers.Authorization = 'Bearer ' + S.token;
  let body = o.body;
  if (body != null && !(body instanceof FormData)) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(body); }
  let res;
  try { res = await fetch(path, { method: o.method || 'GET', headers, body }); }
  catch (e) { throw new Error('Network error: ' + e.message); }
  if (res.status === 401 && S.token) { logout('Session expired. Please sign in again.'); throw new Error('Not signed in'); }
  if (o.raw) {
    if (!res.ok) { let m = 'HTTP ' + res.status; try { m = (await res.json()).detail || m; } catch (e) { /* not json */ } throw new Error(m); }
    return res;
  }
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch (e) { data = { detail: text }; }
  if (!res.ok) {
    let msg = (data && (data.detail || data.error || data.message)) || res.statusText || ('HTTP ' + res.status);
    if (typeof msg !== 'string') msg = Array.isArray(msg) ? msg.map(x => `${(x.loc || []).slice(1).join('.')}: ${x.msg}`).join('; ') : JSON.stringify(msg);
    throw new Error(msg);
  }
  return data;
}
async function download(path, filename, button) {
  if (button) button.disabled = true;
  try {
    const res = await api(path, { raw: true });
    const blob = await res.blob();
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = filename;
    document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    toast('Download started (logged in the audit trail)');
  } catch (e) { toast('Download failed: ' + e.message, 'err'); }
  finally { if (button) button.disabled = false; }
}

// ---------- charts ----------
function chart(id, cfg, description) {
  const el = document.getElementById(id); if (!el) return;
  if (S.charts[id]) { try { S.charts[id].destroy(); } catch (e) { /* ignore */ } delete S.charts[id]; }
  el.setAttribute('role', 'img'); if (description) el.setAttribute('aria-label', description);
  Chart.defaults.color = cssVar('--muted');
  Chart.defaults.borderColor = cssVar('--border');
  Chart.defaults.font.family = cssVar('--font');
  cfg.options = cfg.options || {};
  cfg.options.maintainAspectRatio = false;
  cfg.options.responsive = true;
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) cfg.options.animation = false;
  S.charts[id] = new Chart(el, cfg);
}
const sentColors = () => ({ positive: cssVar('--pos'), negative: cssVar('--neg'), neutral: cssVar('--neu'), mixed: cssVar('--mix'), uncertain: cssVar('--unc') });

// ---------- auth ----------
function showLogin(msg) {
  $('#app').hidden = true; $('#login').hidden = false;
  $('#loginErr').textContent = msg || '';
  const u = $('#loginForm').username; if (u) u.focus();
}
function logout(msg) {
  S.token = null; S.user = null; S.perms = []; S.overview = null; S.sources = null; S.tax = null;
  Object.values(S).forEach(v => { if (v && typeof v === 'object' && 'rendered' in v) v.rendered = false; });
  if (S.map) { try { S.map.remove(); } catch (e) { /* ignore */ } S.map = null; S.mapLayer = null; S.wardLayer = null; S.tiles = false; }
  $$('.page').forEach(p => { p.innerHTML = ''; });
  try { localStorage.removeItem('cs_token'); localStorage.removeItem('cs_user'); } catch (e) { /* ignore */ }
  closeDrawer(); closeModal();
  showLogin(msg);
}
async function login(ev) {
  ev.preventDefault();
  const f = ev.target; $('#loginErr').textContent = '';
  const btn = $('button', f); btn.disabled = true;
  try {
    const d = await api('/api/auth/login', { method: 'POST', body: { username: f.username.value.trim(), password: f.password.value } });
    S.token = d.token; S.user = d.user;
    try { localStorage.setItem('cs_token', S.token); } catch (e) { /* ignore */ }
    f.password.value = '';
    await enterApp();
    if ($('#modalWrap').hidden) $('#main').focus({ preventScroll: true });
  } catch (e) { $('#loginErr').textContent = e.message; }
  finally { btn.disabled = false; }
}
async function enterApp() {
  const me = await api('/api/me');
  S.user = me; S.perms = me.permissions || [];
  $('#login').hidden = true; $('#app').hidden = false;
  $('#userBadge').textContent = `${me.username} · ${label(me.role)}${me.department ? ' · ' + me.department : ''}`;
  applyRoles(document);
  if (me.must_change_password) { passwordDialog(true); return; }
  S.tax = await api('/api/taxonomy');
  showPage(can('dashboards') ? 'overview' : 'reports');
}
function passwordDialog(forced) {
  openModal(`<h3>${forced ? 'Choose your password' : 'Change password'}</h3>
    ${forced ? '<p class="small">Your account was created with a temporary password. Choose your own to continue.</p>' : ''}
    <form id="pwForm" class="form-grid" style="grid-template-columns:1fr">
      <label>Current password <input type="password" name="current" required autocomplete="current-password"></label>
      <label>New password (at least 10 characters) <input type="password" name="next" required minlength="10" autocomplete="new-password"></label>
      <div id="pwErr" class="err" role="alert"></div>
      <div class="row"><button class="btn btn-primary" type="submit">Save</button>${forced ? '' : '<button class="btn" type="button" id="pwCancel">Cancel</button>'}</div>
    </form>`, !forced);
  const c = $('#pwCancel'); if (c) c.addEventListener('click', closeModal);
  $('#pwForm').addEventListener('submit', async ev => {
    ev.preventDefault(); const f = ev.target;
    try {
      await api('/api/auth/change-password', { method: 'POST', body: { current_password: f.current.value, new_password: f.next.value } });
      closeModal(); logout('Password changed. Please sign in with the new password.');
    } catch (e) { $('#pwErr').textContent = e.message; }
  });
}

// ---------- modal / focus ----------
function trapFocus(container, ev) {
  const nodes = $$('a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])', container).filter(n => n.offsetParent !== null);
  if (!nodes.length) return;
  const first = nodes[0], last = nodes[nodes.length - 1];
  if (ev.shiftKey && document.activeElement === first) { ev.preventDefault(); last.focus(); }
  else if (!ev.shiftKey && document.activeElement === last) { ev.preventDefault(); first.focus(); }
}
let modalClosable = true;
function openModal(html, closable = true) {
  modalClosable = closable; S.returnFocus = document.activeElement;
  $('#modal').innerHTML = html; $('#modalWrap').hidden = false;
  const firstField = $('input,select,textarea,button', $('#modal')); (firstField || $('#modal')).focus();
}
function closeModal() {
  if ($('#modalWrap').hidden) return;
  $('#modalWrap').hidden = true;
  if (S.returnFocus && S.returnFocus.focus && document.contains(S.returnFocus)) S.returnFocus.focus();
}

// ---------- navigation ----------
const LOADERS = { overview: loadOverview, explorer: loadExplorer, geo: loadGeo, trends: loadTrends, departments: loadDepartments, alerts: loadAlerts, reports: loadReports, annotation: loadAnnotation, admin: loadAdmin };
function showPage(name) {
  S.page = name;
  $$('#nav button').forEach(b => { if (b.dataset.page === name) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current'); });
  $$('.page').forEach(p => p.classList.toggle('active', p.id === 'page-' + name));
  window.scrollTo({ top: 0 });
  reload();
}
function reload() {
  const fn = LOADERS[S.page];
  if (fn) fn().catch(e => { if (S.token) toast(e.message, 'err'); });
  if (S.page !== 'overview' && can('dashboards')) api('/api/overview?' + winQ()).then(d => { S.overview = d; updateBanner(d); }).catch(() => { /* the page shows its own errors */ });
}
function updateBanner(d) {
  const n = d && d.totals ? Number(d.totals.synthetic || 0) : 0;
  const b = $('#banner');
  if (S.data !== 'live' && n > 0) { b.textContent = `Demonstration data: ${fmt.n(n)} synthetic records are included in these figures and labelled synthetic. They are not RMC statistics.`; b.hidden = false; }
  else b.hidden = true;
}

// ---------- theme ----------
function currentTheme() {
  const a = document.documentElement.getAttribute('data-theme');
  if (a) return a;
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}
function toggleTheme() {
  const t = currentTheme() === 'dark' ? 'light' : 'dark';
  document.documentElement.setAttribute('data-theme', t);
  try { localStorage.setItem('cs_theme', t); } catch (e) { /* ignore */ }
  reload();
}

// ================= OVERVIEW =================
const evidenceChips = ids => can('records.read') ? (ids || []).map(id => `<button type="button" class="cite" data-rec="${fmt.esc(id)}">rec:${fmt.esc(id)}</button>`).join('') : ((ids || []).length ? `<span class="muted small">${fmt.n(ids.length)} supporting records</span>` : '');
async function loadOverview() {
  const root = $('#page-overview');
  root.innerHTML = '<p class="muted">Loading overview…</p>';
  let d;
  try { d = await api('/api/overview?' + winQ()); } catch (e) { root.innerHTML = errBox(e); return; }
  S.overview = d; updateBanner(d);
  const t = d.totals || {}, sent = d.sentiment || {}, intent = d.intent || {}, langs = d.languages || {}, ctypes = d.content_types || {};
  const sTotal = sum(Object.values(sent)), iTotal = sum(Object.values(intent)), lTotal = sum(Object.values(langs));
  const win = (d.window && d.window.label) || winLabel();
  const range = d.window && d.window.from ? `${fmt.date(d.window.from)} – ${fmt.date(d.window.to)}` : win;
  const cats = d.categories || [], depts = d.departments || [], series = d.series || [], alerts = d.emerging || [], topics = d.topics || [];
  const dataWord = { live: 'live sources', all: 'live sources + demo set', synthetic: 'demo set only' }[S.data];
  root.innerHTML = `
    <div class="row between" style="margin-bottom:.6rem">
      <h2>${S.user.role === 'department_user' ? fmt.esc(S.user.department || 'Department') + ' overview' : 'Citywide overview'} <span class="muted small">${fmt.esc(range)} · ${fmt.esc(dataWord)}</span></h2>
      <div id="ovHealth" class="row"></div>
    </div>
    <div class="kpis">
      ${kpi('Records analysed', fmt.n(t.analyzed), `of ${fmt.n(t.records)} ingested from ${fmt.n(t.sources)} sources · ${win}`)}
      ${kpi('Independent civic reports', fmt.n(t.relevant), `${fmt.n(t.relevant_posts)} posts; copies and reports of one incident count once · ${win}`)}
      ${kpi('Negative share', fmt.pct(sTotal ? (sent.negative || 0) / sTotal : null), `of ${fmt.n(sTotal)} reports with a sentiment · ${win}`)}
      ${kpi('Needs verification', fmt.n(t.needs_review), `of ${fmt.n(t.analyzed)} analysed · ${win}`)}
      ${kpi('Located inside the city', fmt.pct(t.relevant ? (t.located || 0) / t.relevant : null), `${fmt.n(t.located)} of ${fmt.n(t.relevant)} name a place; ${fmt.n(t.city_only)} say only Rajkot`)}
    </div>
    <div class="grid">
      ${card('Issue volume over time', `<div class="chart-wrap"><canvas id="ov_series"></canvas></div>${dataTable(['Day', 'Reports', 'Negative', 'Complaints'], series.map(s => [s.date, s.total, s.negative, s.complaints]))}`, `Independent reports per day · ${win}`, 'wide')}
      ${card('Sentiment', `<div class="chart-wrap"><canvas id="ov_sent"></canvas></div>${dataTable(['Sentiment', 'Reports'], SENTIMENTS.map(k => [label(k), sent[k] || 0]))}`, `n = ${fmt.n(sTotal)} · ${win}`)}
      ${card('Intent', `<div class="chart-wrap"><canvas id="ov_intent"></canvas></div>${dataTable(['Intent', 'Reports'], INTENTS.map(k => [label(k), intent[k] || 0]))}`, `n = ${fmt.n(iTotal)} · ${win}`)}
      ${card('Top civic categories', `<div class="chart-wrap tall"><canvas id="ov_cats"></canvas></div>${dataTable(['Category', 'Reports', 'Negative share'], cats.map(c => [label(c.category), c.count, fmt.pct(c.negative_share)]))}`, `Reports per category · ${win}`)}
      ${card('Language distribution', `<div class="chart-wrap"><canvas id="ov_lang"></canvas></div>${dataTable(['Language', 'Reports'], Object.keys(LANGS).map(k => [LANGS[k], langs[k] || 0]))}`, `n = ${fmt.n(lTotal)} · ${win}`)}
      ${card('Kind of text', Object.keys(ctypes).length ? `<div class="strip">${Object.entries(ctypes).sort((x, y) => y[1] - x[1]).map(([k, v]) => `<div class="strip-item"><b>${fmt.n(v)}</b> <span class="muted">${label(k)}</span></div>`).join('')}</div>` : empty(), `First-hand reports, news items and official notices are told apart · ${win}`, 'wide')}
      ${card('Department-wise distribution', depts.length ? `<div class="table-wrap"><table><thead><tr><th>Department</th><th>Reports</th><th>Previous</th><th>Change</th><th>Negative share</th></tr></thead><tbody>
        ${depts.map(x => `<tr><td>${fmt.esc(x.department)}</td><td>${fmt.n(x.count)}</td><td>${fmt.n(x.prev_count)}</td><td>${fmt.delta(x.delta_pct)}</td><td>${fmt.pct(x.negative_share)}</td></tr>`).join('')}
        </tbody></table></div>` : empty(), `Change against the previous period of the same length · ${win}`, 'wide')}
      ${card('Emerging issues and open alerts', (topics.length || alerts.length) ? `
        ${topics.map(x => `<div class="list-item"><div class="row between"><div><span class="badge k-${fmt.esc(x.kind)}">${x.kind === 'phrase_burst' ? 'Phrase burst' : 'New topic'}</span> <b>${fmt.esc(x.title)}</b></div><button type="button" class="btn btn-sm" data-goto="trends">Open in Trends</button></div><div class="muted small">${fmt.n(x.n)} independent reports · score ${fmt.num(x.score, 1)}</div><div>${evidenceChips(x.evidence_ids)}</div></div>`).join('')}
        ${alerts.map(e => `<div class="list-item"><div class="row between"><div>${sevBadge(e.severity)} <b>${fmt.esc(e.title)}</b></div><button type="button" class="btn btn-sm" data-goto="alerts">Open in Alerts</button></div><div class="muted small">${e.category ? label(e.category) : ''}${e.area ? ' · ' + fmt.esc(e.area) : ''}${e.zscore != null ? ' · z = ' + fmt.num(e.zscore, 1) : ''}${e.n ? ' · n = ' + fmt.n(e.n) : ''} · ${fmt.dt(e.created_at)}</div><div>${evidenceChips(e.evidence_ids)}</div></div>`).join('')}` : empty('No emerging issue or open alert'), 'Signals for human verification, each with its numbers and evidence', 'wide')}
    </div>
    ${d.data_note ? `<p class="muted small">${fmt.esc(d.data_note)}</p>` : ''}`;
  const sc = sentColors();
  chart('ov_series', { type: 'line', data: { labels: series.map(s => fmt.date(s.date)), datasets: [
    { label: 'Total', data: series.map(s => s.total), borderColor: PALETTE[0], backgroundColor: PALETTE[0], tension: .3 },
    { label: 'Negative', data: series.map(s => s.negative), borderColor: sc.negative, backgroundColor: sc.negative, tension: .3 },
    { label: 'Complaints', data: series.map(s => s.complaints), borderColor: PALETTE[1], backgroundColor: PALETTE[1], tension: .3 },
  ] }, options: { scales: { y: { beginAtZero: true, ticks: { precision: 0 } } }, plugins: { legend: { position: 'bottom' } } } }, 'Line chart of daily reports, negative reports and complaints. The data table below gives the values.');
  chart('ov_sent', { type: 'doughnut', data: { labels: SENTIMENTS.map(label), datasets: [{ data: SENTIMENTS.map(k => sent[k] || 0), backgroundColor: SENTIMENTS.map(k => sc[k]) }] }, options: { plugins: { legend: { position: 'right' } } } }, 'Doughnut chart of sentiment. The data table below gives the values.');
  chart('ov_intent', { type: 'bar', data: { labels: INTENTS.map(label), datasets: [{ label: 'Reports', data: INTENTS.map(k => intent[k] || 0), backgroundColor: PALETTE[0] }] }, options: { scales: { y: { beginAtZero: true, ticks: { precision: 0 } } }, plugins: { legend: { display: false } } } }, 'Bar chart of intent. The data table below gives the values.');
  chart('ov_cats', { type: 'bar', data: { labels: cats.map(c => label(c.category)), datasets: [{ label: 'Reports', data: cats.map(c => c.count), backgroundColor: cats.map((c, i) => PALETTE[i % PALETTE.length]) }] },
    options: { indexAxis: 'y', scales: { x: { beginAtZero: true, ticks: { precision: 0 } } }, plugins: { legend: { display: false }, tooltip: { callbacks: { afterLabel: ctx => 'negative share ' + fmt.pct(cats[ctx.dataIndex].negative_share) } } } } }, 'Bar chart of reports per category. The data table below gives the values.');
  const lkeys = Object.keys(LANGS);
  chart('ov_lang', { type: 'doughnut', data: { labels: lkeys.map(k => LANGS[k]), datasets: [{ data: lkeys.map(k => langs[k] || 0), backgroundColor: PALETTE }] }, options: { plugins: { legend: { position: 'right' } } } }, 'Doughnut chart of languages. The data table below gives the values.');
  $$('[data-goto]', root).forEach(b => b.addEventListener('click', () => showPage(b.dataset.goto)));
  renderHealth('#ovHealth');
}

async function renderHealth(sel) {
  const el = $(sel); if (!el) return;
  try {
    const h = await api('/api/health');
    const m = h.models || {};
    const dec = m.decider || {}, gen = m.generator || {}, emb = m.embeddings || {};
    el.innerHTML = `${pill(!!dec.ready, 'Decider ' + (dec.ready ? 'ready' : 'down'))}${pill(!!gen.ready, 'Generator ' + (gen.ready ? 'ready' : 'down'))}${pill(!!emb.ready, 'Embeddings ' + (emb.ready ? 'ready' : 'down'))}
      <span class="pill">Last ingest ${fmt.esc(fmt.dt(h.last_ingest))}</span><span class="pill">Awaiting analysis ${fmt.n(h.pending_analysis)}</span>`;
  } catch (e) { el.innerHTML = '<span class="pill bad"><span class="dot"></span>health unavailable</span>'; }
}

// ================= EXPLORER =================
function explorerSkeleton() {
  $('#page-explorer').innerHTML = `
    <div class="card">
      <div class="row between"><h3>Issue Explorer <span class="muted small">searchable source records with classification details</span></h3>
        <div class="row"><button type="button" class="btn" id="f_queue" data-perm="review">Open review queue</button></div></div>
      <div class="filters">
        <label>Search <input id="f_q" placeholder="Text search…"></label>
        <label>Category <select id="f_category"><option value="">All</option>${opts(catList())}</select></label>
        <label>Issue type <select id="f_issue_type"><option value="">All</option>${opts(allIssues())}</select></label>
        <label>Kind of text <select id="f_content_type"><option value="">All</option>${opts(contentTypes())}</select></label>
        <label>Sentiment <select id="f_sentiment"><option value="">All</option>${opts(SENTIMENTS)}</select></label>
        <label>Intent <select id="f_intent"><option value="">All</option>${opts(INTENTS)}</select></label>
        <label>Language <select id="f_language"><option value="">All</option>${opts(Object.keys(LANGS), k => LANGS[k])}</select></label>
        <label>Source <select id="f_source"><option value="">All</option></select></label>
        <label>Area <input id="f_area" placeholder="Locality / ward / road"></label>
        <label>Review status <select id="f_review_status"><option value="">All</option>${opts(REVIEW)}</select></label>
        <label>Flag <select id="f_flag"><option value="">Any</option>${opts(FLAGS)}</select></label>
        <label>Relevance <select id="f_relevant"><option value="">Any</option><option value="true" selected>Relevant only</option><option value="false">Not relevant</option></select></label>
        <label>Lowest confidence <select id="f_max_confidence"><option value="">Any</option><option value="0.6">Below 60%</option><option value="0.45">Below 45%</option></select></label>
        <label>Sort <select id="f_sort"><option value="newest">Newest first</option><option value="oldest">Oldest first</option><option value="least_confident">Least confident first</option><option value="most_severe">Most severe first</option></select></label>
        <div class="actions">
          <button type="button" class="btn btn-primary" id="f_apply">Apply filters</button>
          <button type="button" class="btn" id="f_reset">Reset</button>
          <button type="button" class="btn" id="f_export" data-perm="export">Export CSV</button>
        </div>
      </div>
    </div>
    <div class="card">
      <div class="row between">
        <div id="exMeta" class="muted small" role="status"></div>
        <div class="pager"><button type="button" class="btn btn-sm" id="exPrev">‹ Prev</button><span id="exPage" class="small"></span><button type="button" class="btn btn-sm" id="exNext">Next ›</button></div>
      </div>
      <div class="table-wrap"><table id="exTable">
        <thead><tr><th>Published</th><th>Source</th><th>Language</th><th>Category</th><th>Intent</th><th>Sentiment</th><th>Area</th><th>Review</th><th>Content</th></tr></thead>
        <tbody></tbody></table></div>
    </div>
    <div class="card">
      <h3>Semantic search <span class="muted small">meaning-based retrieval across languages</span></h3>
      <div class="row"><input id="ssQ" aria-label="Semantic search" placeholder="Describe the issue in Gujarati, Hindi or English…"><button type="button" class="btn btn-primary" id="ssBtn">Search</button></div>
      <div id="ssResults"></div>
    </div>`;
  const root = $('#page-explorer');
  applyRoles(root);
  $('#f_apply').addEventListener('click', () => { S.explorer.page = 1; fetchRecords(); });
  $('#f_q').addEventListener('keydown', e => { if (e.key === 'Enter') { S.explorer.page = 1; fetchRecords(); } });
  $('#f_reset').addEventListener('click', () => { $$('.filters input, .filters select', root).forEach(el => { el.value = ''; }); $('#f_sort').value = 'newest'; S.explorer.page = 1; fetchRecords(); });
  $('#f_queue').addEventListener('click', () => { $$('.filters input, .filters select', root).forEach(el => { el.value = ''; }); $('#f_review_status').value = 'needs_verification'; $('#f_sort').value = 'least_confident'; S.explorer.page = 1; fetchRecords(); });
  $('#f_export').addEventListener('click', e => download('/api/export/records.csv?' + exQuery().toString(), `civic-records-${new Date().toISOString().slice(0, 10)}.csv`, e.currentTarget));
  $('#exPrev').addEventListener('click', () => { if (S.explorer.page > 1) { S.explorer.page--; fetchRecords(); } });
  $('#exNext').addEventListener('click', () => { S.explorer.page++; fetchRecords(); });
  const tb = $('#exTable tbody');
  tb.addEventListener('click', e => { const tr = e.target.closest('tr[data-id]'); if (tr) openRecord(tr.dataset.id); });
  tb.addEventListener('keydown', e => { if (e.key !== 'Enter' && e.key !== ' ') return; const tr = e.target.closest('tr[data-id]'); if (tr) { e.preventDefault(); openRecord(tr.dataset.id); } });
  $('#ssBtn').addEventListener('click', semanticSearch);
  $('#ssQ').addEventListener('keydown', e => { if (e.key === 'Enter') semanticSearch(); });
}
async function fillSourceOptions() {
  try {
    S.sources = S.sources || await api('/api/sources');
    const sel = $('#f_source'); if (!sel) return;
    const cur = sel.value;
    sel.innerHTML = '<option value="">All</option>' + (S.sources || []).map(s => `<option value="${fmt.esc(s.id)}">${fmt.esc(s.name || s.id)}</option>`).join('');
    sel.value = cur;
  } catch (e) { /* sources are optional for filtering */ }
}
function exQuery() {
  const g = id => { const el = $(id); return el ? el.value.trim() : ''; };
  return winQ({ q: g('#f_q'), category: g('#f_category'), issue_type: g('#f_issue_type'), content_type: g('#f_content_type'), sentiment: g('#f_sentiment'), intent: g('#f_intent'), language: g('#f_language'), source: g('#f_source'), area: g('#f_area'), review_status: g('#f_review_status'), flag: g('#f_flag'), relevant: g('#f_relevant'), max_confidence: g('#f_max_confidence') });
}
async function loadExplorer() {
  if (!S.explorer.rendered) { explorerSkeleton(); S.explorer.rendered = true; fillSourceOptions(); }
  await fetchRecords();
}
const shown = (r, k) => (r.effective && r.effective[k] != null) ? r.effective[k] : r[k];
const correctedMark = (r, k) => (r.corrected && r.corrected[k] != null && r.corrected[k] !== r[k]) ? `<span class="corrected" title="Corrected by a reviewer">corrected</span>${k === 'primary_category' ? '' : ` <span class="muted small">model said ${r[k] == null ? 'nothing' : label(r[k])}</span>`}` : '';
const areaOf = r => {
  const places = (r.locations || []).filter(l => l.entity_id && l.kind !== 'city');
  const l = places[0] || (r.locations || []).find(x => x.entity_id);
  if (!l) return '<span class="muted">–</span>';
  return `${fmt.esc(l.name)} <span class="muted small">${fmt.esc(l.method || '')}</span>`;
};
async function fetchRecords() {
  const tb = $('#exTable tbody'); const meta = $('#exMeta');
  tb.innerHTML = '<tr><td colspan="9" class="muted">Loading…</td></tr>';
  const p = exQuery(); p.set('page', S.explorer.page); p.set('size', S.explorer.size); p.set('sort', $('#f_sort').value);
  let d;
  try { d = await api('/api/records?' + p.toString()); } catch (e) { tb.innerHTML = `<tr><td colspan="9">${errBox(e)}</td></tr>`; return; }
  const items = d.items || [];
  const total = Number(d.total || 0), size = Number(d.size || S.explorer.size), page = Number(d.page || S.explorer.page);
  const pages = Math.max(1, Math.ceil(total / size));
  meta.textContent = `${fmt.n(total)} records match · ${winLabel()} · showing ${items.length ? (page - 1) * size + 1 : 0}–${(page - 1) * size + items.length}`;
  $('#exPage').textContent = `page ${page} of ${pages}`;
  $('#exPrev').disabled = page <= 1; $('#exNext').disabled = page >= pages;
  if (!items.length) { tb.innerHTML = `<tr><td colspan="9">${empty('No record matches these filters')}</td></tr>`; return; }
  tb.innerHTML = items.map(r => `<tr data-id="${fmt.esc(r.id)}" tabindex="0" aria-label="Open record ${fmt.esc(r.id)}">
    <td class="nowrap">${fmt.dt(r.published_at || r.ingested_at)}</td>
    <td>${fmt.esc(r.source_id)}</td>
    <td><span class="badge gray">${fmt.esc(LANGS[shown(r, 'language')] || label(shown(r, 'language')))}</span>${r.romanized ? ' <span class="muted small">romanised</span>' : ''}${r.language_p != null && r.language_p < 0.55 ? ' <span class="flag">low confidence</span>' : ''}</td>
    <td>${r.analyzed_at ? label(shown(r, 'primary_category')) : '<span class="muted">awaiting analysis</span>'}${correctedMark(r, 'primary_category')}${shown(r, 'issue_type') ? `<div class="muted small">${label(shown(r, 'issue_type'))}</div>` : ''}${r.relevant === false && !(r.corrected && r.corrected.primary_category) ? ' <span class="muted small">(not civic)</span>' : ''}</td>
    <td>${label(shown(r, 'intent'))} <span class="muted small">${r.intent_p != null ? fmt.p(r.intent_p) : ''}</span>${correctedMark(r, 'intent')}</td>
    <td>${sentBadge(shown(r, 'sentiment'), r.corrected && r.corrected.sentiment ? null : r.sentiment_p)}${correctedMark(r, 'sentiment')}</td>
    <td>${areaOf(r)}</td>
    <td>${reviewBadge(r.review_status)}${r.is_duplicate ? ` <span class="badge gray">${r.dedupe_method === 'same_incident' ? 'same incident' : 'copy'}</span>` : ''}${(r.flags || []).map(f => `<span class="flag">${label(f)}</span>`).join('')}</td>
    <td class="text">${fmt.esc(fmt.trunc(r.content_text, 140))}${r.synthetic ? ' <span class="badge syn">synthetic</span>' : ''}</td>
  </tr>`).join('');
}
async function semanticSearch() {
  const q = $('#ssQ').value.trim(); const out = $('#ssResults');
  if (!q) { out.innerHTML = ''; return; }
  out.innerHTML = '<p class="muted">Searching…</p>';
  try {
    const d = await api(`/api/search?q=${encodeURIComponent(q)}&k=20&data=${S.data}`);
    const items = d.items || [];
    out.innerHTML = items.length ? items.map(r => `<button type="button" class="list-btn" data-rec="${fmt.esc(r.id)}"><span class="row between"><span>${label(r.primary_category)} ${sentBadge(r.sentiment)}${r.synthetic ? ' <span class="badge syn">synthetic</span>' : ''}</span><span class="muted small">similarity ${fmt.num(r.score)}</span></span><span class="small">${fmt.esc(fmt.trunc(r.content_text, 220))}</span></button>`).join('') : empty('Nothing similar found');
  } catch (e) { out.innerHTML = errBox(e); }
}

// ================= RECORD DRAWER =================
function closeDrawer() {
  if ($('#drawerWrap').hidden) return;
  $('#drawerWrap').hidden = true;
  if (S.returnFocus && S.returnFocus.focus && document.contains(S.returnFocus)) S.returnFocus.focus();
}
function drawerShell(html) {
  const dr = $('#drawer');
  dr.innerHTML = `<button type="button" class="btn btn-sm close" id="drawerClose">✕ Close</button>${html}`;
  $('#drawerClose').addEventListener('click', closeDrawer);
}
async function openRecord(id) {
  if (!id) return;
  if (!can('records.read')) { toast('Your role sees dashboards and reports; source records are for analysts and department users.', 'err'); return; }
  const wrap = $('#drawerWrap');
  if (wrap.hidden) S.returnFocus = document.activeElement;
  wrap.hidden = false;
  drawerShell('<p class="muted">Loading record…</p>');
  $('#drawer').focus();
  let r;
  try { r = await api(`/api/records/${encodeURIComponent(id)}`); } catch (e) { drawerShell(errBox(e)); return; }
  renderDrawer(r);
}
async function openEvidence(ids) {
  ids = (ids || []).filter(Boolean);
  if (!ids.length) { toast('No supporting records are attached to this item.'); return; }
  if (!can('records.read')) { toast('Your role sees dashboards and reports; source records are for analysts and department users.', 'err'); return; }
  const wrap = $('#drawerWrap');
  if (wrap.hidden) S.returnFocus = document.activeElement;
  wrap.hidden = false;
  drawerShell('<p class="muted">Loading evidence…</p>');
  $('#drawer').focus();
  try {
    const d = await api(`/api/records?ids=${encodeURIComponent(ids.join(','))}&size=100&data=all`);
    drawerShell(`<h3>Evidence <span class="muted small">${fmt.n(d.total)} records</span></h3>${(d.items || []).map(r => `<button type="button" class="list-btn" data-rec="${fmt.esc(r.id)}"><span class="row between"><span>${sentBadge(shown(r, 'sentiment'))} <span class="muted small">${fmt.esc(r.source_id)} · ${fmt.dt(r.published_at || r.ingested_at)}</span></span><span class="muted small">rec:${fmt.esc(r.id)}</span></span><span class="small">${fmt.esc(fmt.trunc(r.content_text, 240))}</span></button>`).join('') || empty('These records are outside your department or no longer exist.')}`);
  } catch (e) { drawerShell(errBox(e)); }
}
function kvRows(pairs) { return `<dl class="kv">${pairs.map(([k, v]) => `<dt>${fmt.esc(k)}</dt><dd>${v == null || v === '' ? '<span class="muted">–</span>' : v}</dd>`).join('')}</dl>`; }
async function gazetteerList() { if (!S.gazetteer) S.gazetteer = await api('/api/gazetteer'); return S.gazetteer; }
function renderDrawer(r) {
  const cats = (r.categories || []).map(c => `<span class="chip-plain">${label(c.category)} ${fmt.p(c.p)}</span>`).join('') || '<span class="muted">–</span>';
  const mv = r.model_versions || {};
  const reviews = r.reviews || [], similar = r.similar || [], places = r.location_reviews || [];
  const url = safeUrl(r.source_url);
  const unresolved = (r.locations || []).filter(l => !l.entity_id);
  const reasons = r.review_reasons || [];
  const canReview = can('review');
  drawerShell(`
    <h3>Record <span class="muted small">${fmt.esc(r.id)}</span></h3>
    <div class="row small">
      <span class="badge gray">${fmt.esc(r.source_id)}</span>
      ${r.synthetic ? '<span class="badge syn">synthetic demo</span>' : ''}
      ${r.is_duplicate ? `<span class="badge gray">${r.dedupe_method === 'same_incident' ? 'same incident as another report' : 'copy of another post'}</span>` : ''}
      ${reviewBadge(r.review_status)}${(r.flags || []).map(f => `<span class="flag">${label(f)}</span>`).join('')}
      ${url ? `<a href="${fmt.esc(url)}" target="_blank" rel="noopener noreferrer">Open source evidence ↗</a>` : '<span class="muted">no source link retained</span>'}
    </div>
    <div class="fulltext" style="margin-top:.6rem">${fmt.esc(r.content_text)}</div>
    ${r.summary_en ? `<p><b>Summary (English, model-written):</b> ${fmt.esc(r.summary_en)}</p>` : ''}
    ${(r.key_phrases || []).length ? `<p>${r.key_phrases.map(k => `<span class="chip-plain">${fmt.esc(k)}</span>`).join('')}</p>` : ''}
    ${reasons.length ? `<div class="warn-note"><b>Why this needs a person:</b> ${reasons.map(fmt.esc).join('; ')}</div>` : ''}
    <h4 style="margin-top:.8rem">Predictions <span class="muted small">(probability per prediction; corrections override, originals stay)</span></h4>
    ${r.analyzed_at ? kvRows([
      ['Language', `${fmt.esc(LANGS[shown(r, 'language')] || label(shown(r, 'language')))} <span class="muted">${fmt.p(r.language_p)}</span> · script ${fmt.esc(r.script || '–')}${r.romanized ? ' · romanised' : ''}${correctedMark(r, 'language')}`],
      ['Civic relevance', `${r.relevant ? 'relevant' : 'not relevant'} <span class="muted">${fmt.p(r.relevance_p)}</span>`],
      ['Primary category', `${label(shown(r, 'primary_category'))}${correctedMark(r, 'primary_category')}${r.corrected && r.corrected.primary_category ? ` <span class="muted small">model said ${label(r.primary_category)}</span>` : ''}`],
      ['All categories', cats],
      ['Issue type', `${label(shown(r, 'issue_type'))} ${r.issue_type_p != null ? `<span class="muted">${fmt.p(r.issue_type_p)}</span>` : ''}${correctedMark(r, 'issue_type')}`],
      ['Kind of text', `${label(r.content_type)} ${r.content_type_p != null ? `<span class="muted">${fmt.p(r.content_type_p)}</span>` : ''}`],
      ['Intent', `${label(shown(r, 'intent'))} <span class="muted">${r.intent_p != null ? fmt.p(r.intent_p) : ''}</span>${correctedMark(r, 'intent')}`],
      ['Sentiment', sentBadge(shown(r, 'sentiment'), r.sentiment_p) + (r.sentiment_target ? ` <span class="muted small">about: ${fmt.esc(r.sentiment_target)}</span>` : '') + correctedMark(r, 'sentiment') + (r.sarcasm ? ' <span class="flag">sarcasm</span>' : '')],
      ['Impact described', r.severity != null ? `${fmt.esc(SEVERITY_WORDS[Math.round(r.severity)] || r.severity)} <span class="muted">(${fmt.num(r.severity, 1)} of 4)</span>` : null],
      ['Location evidence', label(shown(r, 'location_method'))],
    ]) : '<p class="muted small">Awaiting analysis.</p>'}
    <h4>Locations <span class="muted small">points on maps are approximate locality centroids, never post coordinates</span></h4>
    ${places.length ? `<div class="table-wrap"><table><thead><tr><th>Place</th><th>Kind</th><th>Evidence</th><th>Confidence</th><th>Status</th>${canReview ? '<th></th>' : ''}</tr></thead><tbody>
      ${places.map(l => `<tr><td>${fmt.esc(l.name)}</td><td>${fmt.esc(l.kind)}</td><td>${fmt.esc(l.method)}</td><td>${fmt.p(l.confidence)}</td><td>${fmt.esc(label(l.status))}${l.verified_by ? ` <span class="muted small">${fmt.esc(l.verified_by)}</span>` : ''}</td>
        ${canReview ? `<td class="nowrap"><button type="button" class="btn btn-sm" data-loc="confirm" data-entity="${fmt.esc(l.entity_id)}">Confirm</button> <button type="button" class="btn btn-sm" data-loc="reject" data-entity="${fmt.esc(l.entity_id)}">Reject</button></td>` : ''}</tr>`).join('')}</tbody></table></div>` : '<p class="muted small">No place in the directory was matched.</p>'}
    ${unresolved.length ? `<p class="small muted">Mentioned but not in the directory: ${unresolved.map(l => fmt.esc(l.name)).join(', ')}</p>` : ''}
    ${canReview ? '<div class="inline-form" style="margin:.4rem 0"><label>Add a place <select id="locAdd"><option value="">Loading…</option></select></label><button type="button" class="btn btn-sm" id="locAddBtn">Add</button></div>' : ''}
    <h4 style="margin-top:.8rem">Provenance</h4>
    ${kvRows([
      ['Published', fmt.dt(r.published_at)], ['Ingested', fmt.dt(r.ingested_at)], ['Analysed', fmt.dt(r.analyzed_at)], ['Retained until', fmt.date(r.retention_expiry)],
      ['Source record id', fmt.esc(r.source_record_id)], ['Incident cluster', r.dedupe_cluster ? `${fmt.esc(r.dedupe_cluster)} <span class="muted small">(${fmt.n(r.cluster_size)} posts, counted once)</span>` : null],
      ['Models', `decider ${fmt.esc(mv.decider || '–')} · generator ${fmt.esc(mv.generator || '–')} · embeddings ${fmt.esc(mv.embed || '–')} · prompt ${fmt.esc(mv.prompt || '–')}`],
    ])}
    ${similar.length ? `<h4>Similar records</h4>${similar.map(s => `<button type="button" class="list-btn" data-rec="${fmt.esc(s.id)}"><span class="muted small">${fmt.num(s.score, 3)}</span> <span class="small">${fmt.esc(fmt.trunc(s.content_text, 160))}</span></button>`).join('')}` : ''}
    ${reviews.length ? `<h4 style="margin-top:.8rem">Review history</h4>${reviews.map(v => `<div class="list-item small">${reviewBadge(v.review_status)} <b>${fmt.esc(v.reviewer)}</b> · ${fmt.dt(v.created_at)}${v.changes && Object.keys(v.changes).length ? ` · ${fmt.esc(JSON.stringify(v.changes))}` : ''}${v.note ? `<div>${fmt.esc(v.note)}</div>` : ''}</div>`).join('')}` : ''}
    ${canReview ? `<form id="reviewForm" class="review">
      <h4>Analyst review <span class="muted small">original evidence is never overwritten</span></h4>
      <div class="form-grid">
        <label>Status <select name="review_status">${opts(['relevant', 'irrelevant', 'needs_verification', 'corrected', 'excluded'], label, r.review_status === 'pending' ? 'relevant' : r.review_status)}</select></label>
        <label>Primary category <select name="primary_category"><option value="">(keep)</option>${opts(catList())}</select></label>
        <label>Issue type <select name="issue_type"><option value="">(keep)</option>${opts(issueList(shown(r, 'primary_category')))}</select></label>
        <label>Sentiment <select name="sentiment"><option value="">(keep)</option>${opts(SENTIMENTS)}</select></label>
        <label>Intent <select name="intent"><option value="">(keep)</option>${opts(INTENTS)}</select></label>
        <label>Language <select name="language"><option value="">(keep)</option>${opts(Object.keys(LANGS), k => LANGS[k])}</select></label>
      </div>
      <fieldset class="row" style="border:0;padding:0;margin:.3rem 0"><legend class="small muted">Flags (a flagged record leaves the counts)</legend>${FLAGS.map(f => `<label class="check"><input type="checkbox" name="flag" value="${f}" ${(r.flags || []).includes(f) ? 'checked' : ''}> ${label(f)}</label>`).join('')}</fieldset>
      <label>Note <textarea name="note" rows="2" placeholder="Why this decision?"></textarea></label>
      <div class="row" style="margin-top:.5rem"><button class="btn btn-primary" type="submit">Submit review</button></div>
    </form>
    ${r.cluster_size > 1 ? `<div class="review"><h4>All ${fmt.n(r.cluster_size)} copies in this cluster</h4><div class="inline-form"><label>Mark every copy <select id="clStatus">${opts(['needs_verification', 'relevant', 'irrelevant', 'excluded'])}</select></label><button type="button" class="btn btn-sm" id="clApply">Apply to cluster</button></div></div>` : ''}` : ''}
    ${can('admin') ? '<div class="review"><h4>Deletion</h4><p class="small muted">For a data-subject request or a source takedown. The record and everything derived from it are erased; only hashes remain so that it cannot return.</p><button type="button" class="btn btn-sm btn-danger" id="eraseBtn">Erase this record</button></div>' : ''}`);
  if (canReview) {
    const select = $('#locAdd');
    gazetteerList().then(list => { select.innerHTML = '<option value="">Choose…</option>' + list.filter(g => g.kind !== 'city').map(g => `<option value="${fmt.esc(g.id)}">${fmt.esc(g.name)} (${fmt.esc(g.kind)})</option>`).join(''); }).catch(() => { select.innerHTML = '<option value="">Unavailable</option>'; });
    const locCall = async (action, entity_id) => {
      try { await api(`/api/records/${encodeURIComponent(r.id)}/locations`, { method: 'POST', body: { entity_id, action } }); toast('Location updated'); openRecord(r.id); }
      catch (e) { toast(e.message, 'err'); }
    };
    $$('[data-loc]', $('#drawer')).forEach(b => b.addEventListener('click', () => locCall(b.dataset.loc, b.dataset.entity)));
    $('#locAddBtn').addEventListener('click', () => { if (select.value) locCall('add', select.value); });
    const form = $('#reviewForm');
    form.addEventListener('submit', async ev => {
      ev.preventDefault();
      const f = ev.target; const body = { review_status: f.review_status.value, note: f.note.value.trim(), flags: $$('input[name=flag]:checked', f).map(c => c.value) };
      ['primary_category', 'issue_type', 'sentiment', 'intent', 'language'].forEach(k => { if (f[k].value) body[k] = f[k].value; });
      const btn = $('button[type=submit]', f); btn.disabled = true;
      try {
        await api(`/api/records/${encodeURIComponent(r.id)}/review`, { method: 'POST', body });
        toast('Review recorded');
        openRecord(r.id);
        if (S.page === 'explorer') fetchRecords();
      } catch (e) { toast(e.message, 'err'); btn.disabled = false; }
    });
    form.primary_category.addEventListener('change', () => {
      form.issue_type.innerHTML = '<option value="">(keep)</option>' + opts(issueList(form.primary_category.value || shown(r, 'primary_category')));
    });
    const cl = $('#clApply');
    if (cl) cl.addEventListener('click', async () => {
      try { const o = await api(`/api/clusters/${encodeURIComponent(r.dedupe_cluster)}/review`, { method: 'POST', body: { review_status: $('#clStatus').value, note: 'Cluster decision from the record drawer' } }); toast(`Applied to ${o.records} records`); openRecord(r.id); }
      catch (e) { toast(e.message, 'err'); }
    });
  }
  const er = $('#eraseBtn');
  if (er) er.addEventListener('click', async () => {
    const reason = window.prompt('Reason for the deletion register (required):', '');
    if (!reason) return;
    try { await api('/api/admin/deletions', { method: 'POST', body: { kind: 'record', reference: String(r.id), reason } }); toast('Record erased'); closeDrawer(); if (S.page === 'explorer') fetchRecords(); }
    catch (e) { toast(e.message, 'err'); }
  });
}

// ================= GEO =================
function geoSkeleton() {
  $('#page-geo').innerHTML = `
    <div class="split">
      <div class="card map-card">
        <div class="row between">
          <h3>Geographic concentration <span class="muted small" id="geoWin"></span></h3>
          <label>Category <select id="geoCat"><option value="">All categories</option>${opts(catList(false))}</select></label>
        </div>
        <div id="map" role="region" aria-label="Map of located reports. The Areas list beside it gives the same data."></div>
        <p class="caveat" id="geoCaveat">Points are approximate locality centroids from the civic gazetteer, never the coordinates of a post. Circle size is the report count; colour is the negative share. Records without location evidence are not shown.</p>
      </div>
      <div>
        <div class="card" id="geoCoverage"></div>
        <div class="card">
          <div class="row between"><h3>Areas</h3><label>Sort <select id="geoSort"><option value="count">By count</option><option value="negative">By negative share</option><option value="name">By name</option></select></label></div>
          <div id="geoList" class="area-list"></div>
        </div>
        <div class="card" id="geoWards"></div>
      </div>
    </div>`;
  $('#geoCat').addEventListener('change', fetchGeo);
  $('#geoSort').addEventListener('change', () => { S.geo.sort = $('#geoSort').value; renderGeoList(); });
  $('#geoList').addEventListener('click', e => {
    const it = e.target.closest('.area-item'); if (!it) return;
    const a = (S.geo.data && S.geo.data.areas || []).find(x => String(x.entity_id) === it.dataset.id);
    if (a && a.lat != null && a.lon != null && S.map) { S.map.setView([a.lat, a.lon], 14); const m = S.geo.markers && S.geo.markers[String(a.entity_id)]; if (m) m.openPopup(); }
  });
}
async function loadGeo() {
  if (!S.geo.rendered) {
    if (S.map) { try { S.map.remove(); } catch (e) { /* ignore */ } S.map = null; S.mapLayer = null; S.wardLayer = null; }
    geoSkeleton(); S.geo.rendered = true;
  }
  $('#geoWin').textContent = winLabel();
  if (!S.map) {
    S.map = L.map('map', { scrollWheelZoom: false }).setView([22.3039, 70.8022], 12);
    if (S.meta.tile_url) { L.tileLayer(S.meta.tile_url, { maxZoom: 19, attribution: S.meta.tile_attribution || '' }).addTo(S.map); S.tiles = true; }
    else $('#geoCaveat').textContent += ' No base map is configured for this deployment.';
  }
  setTimeout(() => { try { S.map.invalidateSize(); } catch (e) { /* ignore */ } }, 60);
  await fetchGeo();
}
function negColor(share) { const s = Math.max(0, Math.min(1, Number(share) || 0)); return `hsl(${Math.round(120 * (1 - s))},62%,45%)`; }
async function fetchGeo() {
  const cat = $('#geoCat').value; const cov = $('#geoCoverage');
  cov.innerHTML = '<p class="muted">Loading…</p>';
  let d;
  try { d = await api('/api/geo?' + winQ({ category: cat })); } catch (e) { cov.innerHTML = errBox(e); return; }
  S.geo.data = d;
  const c = d.coverage || {};
  cov.innerHTML = `<h3>Location coverage</h3><div class="kpi" style="box-shadow:none"><div class="v">${fmt.num(c.pct, 1)}%</div>
    <div class="d">${fmt.n(c.located)} of ${fmt.n(c.total)} independent reports name a place inside the city · ${fmt.n(c.city_only)} say only Rajkot · ${fmt.n(c.unlocated)} give no location · ${fmt.esc(winLabel())}${cat ? ' · ' + label(cat) : ''}</div></div>
    <p class="caveat">${fmt.esc(d.note || '')}</p>`;
  if (S.mapLayer) S.mapLayer.clearLayers(); else S.mapLayer = L.layerGroup().addTo(S.map);
  if (S.wardLayer) { S.map.removeLayer(S.wardLayer); S.wardLayer = null; }
  const wardCount = {}; (d.wards || []).forEach(w => { wardCount[w.ward_id] = w; });
  if ((d.ward_boundaries || []).length) {
    S.wardLayer = L.geoJSON({ type: 'FeatureCollection', features: d.ward_boundaries.map(b => ({ type: 'Feature', geometry: b.geometry, properties: { ward_id: b.ward_id, name: b.name } })) }, {
      style: f => { const w = wardCount[f.properties.ward_id]; return { color: cssVar('--accent'), weight: 1, fillOpacity: w ? Math.min(.35, .08 + w.count * .02) : .03 }; },
      onEachFeature: (f, layer) => { const w = wardCount[f.properties.ward_id]; const el = document.createElement('div'); el.innerHTML = `<b>${fmt.esc(f.properties.name)}</b><br>${w ? `${fmt.n(w.count)} reports, ${fmt.n(w.negative)} negative` : 'no located reports'}`; layer.bindPopup(el); },
    }).addTo(S.map);
  }
  S.geo.markers = {};
  (d.areas || []).forEach(a => {
    if (a.lat == null || a.lon == null) return;
    const share = a.count ? (a.negative || 0) / a.count : 0;
    const radius = Math.min(40, 6 + Math.sqrt(Number(a.count) || 0) * 3);
    const m = L.circleMarker([a.lat, a.lon], { radius, color: negColor(share), fillColor: negColor(share), fillOpacity: .55, weight: 1 });
    const el = document.createElement('div');
    el.innerHTML = `<b>${fmt.esc(a.name)}</b>${a.name_gu ? ` <span style="opacity:.7">${fmt.esc(a.name_gu)}</span>` : ''}<br><small>${fmt.esc(a.kind || '')}${a.approx ? ' · approximate centroid' : ''}</small><br>
      ${fmt.n(a.count)} reports · ${fmt.n(a.negative)} negative (${fmt.pct(share)})<br>explicit ${fmt.n(a.explicit)} · metadata ${fmt.n(a.metadata)} · inferred ${fmt.n(a.inferred)} · reviewer-verified ${fmt.n(a.human)}<br>
      ${(a.top_categories || []).slice(0, 4).map(t => `${label(t.category)} ${fmt.n(t.count)}`).join(' · ')}`;
    m.bindPopup(el);
    m.addTo(S.mapLayer); S.geo.markers[String(a.entity_id)] = m;
  });
  renderGeoList();
  const wards = d.wards || [];
  $('#geoWards').innerHTML = `<h3>Wards <span class="muted small">reports that name a ward${(d.ward_boundaries || []).length ? ' or a locality inside one' : ''}</span></h3>` + (wards.length ? `<div class="table-wrap"><table><thead><tr><th>Ward</th><th>Reports</th><th>Negative</th></tr></thead><tbody>${wards.map(w => `<tr><td>${fmt.esc(w.name)}</td><td>${fmt.n(w.count)}</td><td>${fmt.n(w.negative)}</td></tr>`).join('')}</tbody></table></div>` : empty('No report names a ward in this window')) + ((d.ward_boundaries || []).length ? '' : '<p class="caveat">Upload the official ward GeoJSON in Administration to add polygons and assign localities to wards.</p>');
}
function renderGeoList() {
  const el = $('#geoList'); const areas = ((S.geo.data && S.geo.data.areas) || []).slice();
  const s = S.geo.sort;
  areas.sort((a, b) => s === 'name' ? String(a.name).localeCompare(String(b.name)) : s === 'negative' ? ((b.count ? b.negative / b.count : 0) - (a.count ? a.negative / a.count : 0)) : (b.count || 0) - (a.count || 0));
  el.innerHTML = areas.length ? areas.map(a => `<button type="button" class="area-item" data-id="${fmt.esc(a.entity_id)}"><span><b>${fmt.esc(a.name)}</b> <span class="muted small">${fmt.esc(a.kind || '')}</span><br><span class="muted small">${(a.top_categories || []).slice(0, 2).map(t => `${label(t.category)} ${fmt.n(t.count)}`).join(' · ')}</span></span>
    <span class="nowrap small" style="text-align:right">${fmt.n(a.count)}<br><span>${fmt.pct(a.count ? (a.negative || 0) / a.count : null)} neg</span></span></button>`).join('') : empty('No located reports in this window');
}

// ================= TRENDS & EMERGING =================
const KIND_LABEL = { phrase_burst: 'Phrase burst', novel_cluster: 'New topic' };
function topicCard(t) {
  const cats = (t.categories || []).map(c => `<span class="chip-plain">${label(c)}</span>`).join(' ');
  const areas = (t.areas || []).map(a => `${fmt.esc(a.name)} (${fmt.n(a.n)})`).join(', ');
  const langs = (t.languages || []).map(l => LANGS[l] || l).join(', ');
  const stat = t.kind === 'phrase_burst' ? `observed ${fmt.n(t.observed)} vs expected ${fmt.num(t.expected, 1)} independent reports in ${t.window_hours} h` : `${fmt.n(t.n)} records with no close match in the previous ${t.baseline_days} days`;
  return `<div class="topic">
    <div class="row between"><div><span class="badge k-${fmt.esc(t.kind)}">${KIND_LABEL[t.kind] || label(t.kind)}</span> <b>${fmt.esc(t.title)}</b>${t.data_scope && t.data_scope !== 'live' ? ' <span class="badge syn">includes demo data</span>' : ''}</div><div><span class="muted small">score</span> <span class="score">${fmt.num(t.score, 1)}</span></div></div>
    ${t.what_is_new ? `<div class="small" style="margin-top:.25rem">${fmt.esc(t.what_is_new)}</div>` : ''}
    <div class="muted small" style="margin-top:.3rem">${stat}${t.department ? ' · ' + fmt.esc(t.department) : ''} · first seen ${fmt.dt(t.first_seen)}${langs ? ' · ' + fmt.esc(langs) : ''}</div>
    <div class="row" style="margin-top:.35rem;flex-wrap:wrap;gap:.3rem">${cats}${areas ? `<span class="muted small">· ${areas}</span>` : ''}</div>
    ${(t.samples || []).length ? `<ul class="samples">${t.samples.map(x => `<li><button type="button" class="cite" data-rec="${fmt.esc(x.id)}">rec:${fmt.esc(x.id)}</button> ${fmt.esc(fmt.trunc(x.text, 160))}</li>`).join('')}</ul>` : ''}
    ${can('records.read') ? `<div class="row" style="margin-top:.4rem"><button type="button" class="btn btn-sm" data-evidence="${fmt.esc((t.evidence_ids || []).join(','))}">Open evidence (${fmt.n((t.evidence_ids || []).length)})</button></div>` : ''}
  </div>`;
}
async function loadTrends() {
  const root = $('#page-trends');
  root.innerHTML = '<p class="muted">Loading trends…</p>';
  let topics, tr;
  try { [topics, tr] = await Promise.all([api('/api/emerging?status=active'), api(`/api/trends?days=${S.trends.days}&data=${S.data}`)]); }
  catch (e) { root.innerHTML = errBox(e); return; }
  topics = Array.isArray(topics) ? topics : [];
  const bursts = topics.filter(t => t.kind === 'phrase_burst'), novel = topics.filter(t => t.kind === 'novel_cluster');
  const totals = Object.entries(tr.daily || {}).map(([c, v]) => [c, sum(v)]).sort((a, b) => b[1] - a[1]);
  const topCats = totals.slice(0, 6).map(x => x[0]);
  const wkCats = Object.entries(tr.weekly || {}).map(([c, v]) => [c, sum(v.map(x => x.n))]).sort((a, b) => b[1] - a[1]).slice(0, 5).map(x => x[0]);
  const base = tr.baseline || [];
  root.innerHTML = `
    <div class="row between" style="margin-bottom:.6rem">
      <h2>Trends &amp; emerging issues <span class="muted small">last ${tr.days} days · detectors run every 10 minutes on live data</span></h2>
      <div class="row"><label>Series window <select id="trDays">${[14, 28, 56, 90, 120].map(d => `<option value="${d}" ${d == S.trends.days ? 'selected' : ''}>${d} days</option>`).join('')}</select></label></div>
    </div>
    <div class="kpis">
      ${kpi('Active emerging topics', fmt.n(topics.length), 'phrase bursts + new topics')}
      ${kpi('Phrase bursts', fmt.n(bursts.length), 'key phrases above their baseline rate')}
      ${kpi('New topics', fmt.n(novel.length), 'clusters with no close precedent in the baseline')}
      ${kpi('Categories trending up', fmt.n(base.filter(b => b.delta_pct != null && b.delta_pct >= 25).length), 'this week ≥ 25% above the 3-week average')}
    </div>
    <div class="grid">
      ${card('Emerging topics', topics.length ? topics.map(topicCard).join('') : empty('No emerging topic detected in the current window. Detection needs at least 3 independent reports.'),
        'Ranked by a score you can recompute. Phrase bursts compare the last 48 h with the previous 14 days per key phrase, counted over independent reports: score = (observed − expected) / √(expected + 1). New topics are recent records whose nearest earlier record is far away in embedding space and which agree with each other.', 'wide')}
      ${card('Category volume, daily', '<div class="chart-wrap tall"><canvas id="tr_daily"></canvas></div>', `Top ${topCats.length} categories by volume · independent reports per day`, 'wide')}
      ${card('This week vs baseline', base.length ? `<div class="table-wrap"><table><thead><tr><th>Category</th><th>Department</th><th>Last 7 d</th><th>3-week avg</th><th>Change</th><th>Negative share</th><th>Before</th></tr></thead><tbody>
        ${base.map(b => `<tr><td>${label(b.category)}</td><td class="small">${fmt.esc(b.department || '–')}</td><td>${fmt.n(b.current_7d)}</td><td>${fmt.num(b.baseline_weekly_avg, 1)}</td><td>${fmt.delta(b.delta_pct)}</td><td>${fmt.pct(b.negative_share)}</td><td>${fmt.pct(b.prev_negative_share)}</td></tr>`).join('')}
        </tbody></table></div>` : empty(), 'Baseline = average of the three previous weeks', 'wide')}
      ${card('Negative share by week', '<div class="chart-wrap"><canvas id="tr_neg"></canvas></div>', `Top ${wkCats.length} categories · share of reports labelled negative`, 'half')}
      ${card('Complaints by week', '<div class="chart-wrap"><canvas id="tr_compl"></canvas></div>', 'Reports with intent = complaint', 'half')}
      ${card('Hour of day', '<div class="chart-wrap"><canvas id="tr_hours"></canvas></div>', 'Posting time (Asia/Kolkata)')}
      ${card('Day of week', '<div class="chart-wrap"><canvas id="tr_dow"></canvas></div>', 'Monday to Sunday')}
    </div>
    <p class="muted small">${fmt.esc(tr.note || '')}</p>`;
  const labels = (tr.dates || []).map(d => fmt.date(d));
  chart('tr_daily', { type: 'line', data: { labels, datasets: topCats.map((c, i) => ({ label: label(c), data: tr.daily[c], borderColor: PALETTE[i % PALETTE.length], backgroundColor: PALETTE[i % PALETTE.length], tension: .3, pointRadius: 2 })) }, options: { scales: { y: { beginAtZero: true, ticks: { precision: 0 } } }, plugins: { legend: { position: 'bottom' } } } }, 'Line chart of daily reports for the top categories.');
  const wl = (tr.weeks || []).map(w => fmt.date(w));
  const sc = sentColors();
  chart('tr_neg', { type: 'line', data: { labels: wl, datasets: wkCats.map((c, i) => ({ label: label(c), data: tr.weekly[c].map(x => x.n ? Math.round(1000 * x.neg / x.n) / 10 : null), borderColor: PALETTE[i % PALETTE.length], backgroundColor: PALETTE[i % PALETTE.length], tension: .3, spanGaps: true })) }, options: { scales: { y: { beginAtZero: true, max: 100, ticks: { callback: v => v + '%' } } }, plugins: { legend: { position: 'bottom' } } } }, 'Line chart of negative share per week.');
  chart('tr_compl', { type: 'bar', data: { labels: wl, datasets: wkCats.map((c, i) => ({ label: label(c), data: tr.weekly[c].map(x => x.complaints), backgroundColor: PALETTE[i % PALETTE.length], stack: 's' })) }, options: { scales: { x: { stacked: true }, y: { stacked: true, beginAtZero: true, ticks: { precision: 0 } } }, plugins: { legend: { position: 'bottom' } } } }, 'Stacked bars of complaints per week.');
  chart('tr_hours', { type: 'bar', data: { labels: Array.from({ length: 24 }, (_, h) => `${h}h`), datasets: [{ label: 'Reports', data: tr.hours || [], backgroundColor: PALETTE[0] }] }, options: { scales: { y: { beginAtZero: true, ticks: { precision: 0 } } }, plugins: { legend: { display: false } } } }, 'Bars of reports by hour of day.');
  chart('tr_dow', { type: 'bar', data: { labels: ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'], datasets: [{ label: 'Reports', data: tr.weekdays || [], backgroundColor: sc.negative }] }, options: { scales: { y: { beginAtZero: true, ticks: { precision: 0 } } }, plugins: { legend: { display: false } } } }, 'Bars of reports by day of week.');
  $('#trDays').addEventListener('change', () => { S.trends.days = Number($('#trDays').value) || 28; loadTrends(); });
  $$('[data-evidence]', root).forEach(b => b.addEventListener('click', () => openEvidence(b.dataset.evidence.split(','))));
}

// ================= DEPARTMENTS =================
async function loadDepartments() {
  const root = $('#page-departments');
  root.innerHTML = '<p class="muted">Loading department analytics…</p>';
  let list;
  try { list = await api('/api/departments?' + winQ()); } catch (e) { root.innerHTML = errBox(e); return; }
  if (!Array.isArray(list) || !list.length) { root.innerHTML = card('Department analytics', empty('No department is assigned to this account, or there is no data in the window')); return; }
  root.innerHTML = `<div class="row between"><h2>Department analytics <span class="muted small">${fmt.esc(winLabel())} · change against the previous period</span></h2>${can('export') ? '<button type="button" class="btn btn-sm" id="depExport">Export CSV</button>' : ''}</div>` + list.map(deptCard).join('');
  const ex = $('#depExport');
  if (ex) ex.addEventListener('click', e => download('/api/export/departments.csv?' + winQ().toString(), 'civic-departments.csv', e.currentTarget));
  $$('[data-regen]', root).forEach(b => b.addEventListener('click', async () => {
    b.disabled = true; b.textContent = 'Generating…';
    try { await api(`/api/departments/${encodeURIComponent(b.dataset.regen)}/summarize?` + winQ(), { method: 'POST' }); toast('Summary regenerated'); loadDepartments(); }
    catch (e) { toast(e.message, 'err'); b.disabled = false; b.textContent = 'Regenerate summary'; }
  }));
}
function citeText(text) {
  return fmt.esc(text).replace(/\[rec:([0-9]+)\]/g, (m, id) => can('records.read') ? `<button type="button" class="cite" data-rec="${id}">rec:${id}</button>` : `<span class="muted small">rec:${id}</span>`);
}
function deptCard(d) {
  const s = d.summary;
  const g = (s && s.grounding) || {};
  return `<div class="card">
    <div class="dept-head">
      <div><h3>${fmt.esc(d.department)}</h3><div class="muted small">${(d.categories || []).map(label).join(' · ')}</div></div>
      <div class="metrics"><span>Reports <b>${fmt.n(d.count)}</b></span><span>Previous <b>${fmt.n(d.prev_count)}</b></span><span>Change ${fmt.delta(d.delta_pct)}</span><span>Negative share <b>${fmt.pct(d.negative_share)}</b> <span class="muted">was ${fmt.pct(d.prev_negative_share)}</span></span><span>Needs verification <b>${fmt.n(d.needs_review)}</b></span></div>
    </div>
    <div class="grid" style="margin-top:.6rem">
      <div><h4>Recurring issue types</h4>${(d.top_issues || []).length ? `<div class="table-wrap"><table><tbody>${d.top_issues.map(t => `<tr><td>${label(t.issue_type || t.category)}<div class="muted small">${label(t.category)}</div></td><td class="nowrap">${fmt.n(t.count)}</td></tr>`).join('')}</tbody></table></div>` : empty()}</div>
      <div><h4>Areas associated</h4>${(d.areas || []).length ? `<div class="table-wrap"><table><tbody>${d.areas.map(a => `<tr><td>${fmt.esc(a.name)}</td><td class="nowrap">${fmt.n(a.count)}</td></tr>`).join('')}</tbody></table></div>` : empty('No named place in this window')}</div>
    </div>
    <h4 style="margin-top:.8rem">Grounded summary ${s && s.insufficient ? '<span class="badge gray">insufficient sample</span>' : ''} ${s && s.model ? `<span class="muted small">${fmt.esc(s.model)} · ${fmt.dt(s.generated_at)}${g.evidence_n != null && !s.insufficient ? ` · ${fmt.n(g.cited)} of ${fmt.n(g.evidence_n)} records cited${g.removed ? `, ${fmt.n(g.removed)} unverifiable citations removed` : ''}` : ''}</span>` : ''}</h4>
    ${s && s.text ? `<div class="summary">${citeText(s.text)}</div>` : '<p class="muted small">No summary generated yet for this window; summaries run hourly for the last 7 days.</p>'}
    ${can('summaries.generate') ? `<div class="row" style="margin:.4rem 0"><button type="button" class="btn btn-sm" data-regen="${fmt.esc(d.department)}">Regenerate summary</button></div>` : ''}
    ${(d.priorities || []).length ? `<h4 style="margin-top:.6rem">Suggested investigation priorities</h4>${d.priorities.map((p, i) => `<div class="list-item"><b>${i + 1}. ${fmt.esc(p.title)}</b><div class="small">${fmt.esc(p.reason)}</div><div>${evidenceChips(p.evidence_ids)}</div></div>`).join('')}` : ''}
    ${(d.uncertain || []).length ? `<h4 style="margin-top:.6rem">Uncertain or conflicting findings <span class="muted small">${fmt.n(d.needs_review)} await verification · ${fmt.n(d.unclear_sentiment)} mixed or unclear sentiment</span></h4>${d.uncertain.map(r => can('records.read') ? `<button type="button" class="list-btn" data-rec="${fmt.esc(r.id)}">${sentBadge(r.sentiment)} <span class="small">${fmt.esc(fmt.trunc(r.content_text, 160))}</span>${(r.reasons || []).length ? `<br><span class="muted small">${fmt.esc(r.reasons.join('; '))}</span>` : ''}</button>` : `<div class="list-item small">${sentBadge(r.sentiment)} ${fmt.esc((r.reasons || []).join('; '))}</div>`).join('')}` : ''}
    ${(d.representative || []).length && can('records.read') ? `<h4 style="margin-top:.6rem">Representative records</h4>${d.representative.map(r => `<button type="button" class="list-btn" data-rec="${fmt.esc(r.id)}">${sentBadge(r.sentiment)} <span class="muted small">${fmt.date(r.published_at)}</span><br><span class="small">${fmt.esc(fmt.trunc(r.content_text, 220))}</span></button>`).join('')}` : ''}
  </div>`;
}

// ================= ALERTS =================
const ALERT_KINDS = ['volume_spike', 'negative_share', 'locality_repeat', 'multi_source_rise', 'suspicious_volume', 'emerging_topic', 'source_failure'];
const FLAG_TEXT = { single_source: 'one source', new_source: 'new source', thin_baseline: 'short history', activity_adjusted: 'scaled for source activity', verify: 'verify first' };
function alertsSkeleton() {
  $('#page-alerts').innerHTML = `
    <div class="card">
      <div class="row between">
        <h3>Alerts Center <span class="muted small">one alert per situation; signals for verification, not findings</span></h3>
        <div class="row">
          <label>Status <select id="alStatus">${opts(['open', 'acknowledged', 'resolved', 'dismissed', 'cleared', 'all'], label, S.alerts.status)}</select></label>
          <label>Kind <select id="alKind"><option value="">All</option>${opts(ALERT_KINDS)}</select></label>
          <button type="button" class="btn btn-sm" id="alExport" data-perm="export">Export CSV</button>
        </div>
      </div>
      <div id="alList"></div>
    </div>
    <div class="card" id="alRulesCard" data-perm="alerts.configure"><h3>Alert rules <span class="muted small">thresholds are configurable; every change is audited with its old and new values</span></h3><div id="alRules"></div></div>
    <div class="card" id="alNotifCard" data-perm="alerts.configure"><h3>Delivery <span class="muted small">the dashboard always shows alerts; webhook and email are optional</span></h3><div id="alNotif"></div></div>`;
  $('#alStatus').addEventListener('change', () => { S.alerts.status = $('#alStatus').value; fetchAlerts(); });
  $('#alKind').addEventListener('change', () => { S.alerts.kind = $('#alKind').value; fetchAlerts(); });
  $('#alExport').addEventListener('click', e => download(`/api/export/alerts.csv?status=${encodeURIComponent(S.alerts.status)}`, 'civic-alerts.csv', e.currentTarget));
  $('#alList').addEventListener('click', async e => {
    const ev = e.target.closest('[data-evidence]');
    if (ev) { openEvidence(ev.dataset.evidence.split(',')); return; }
    const b = e.target.closest('[data-alert-status]'); if (!b) return;
    const box = b.closest('.list-item'); const note = $('.alNote', box) ? $('.alNote', box).value.trim() : '';
    try { await api(`/api/alerts/${encodeURIComponent(b.dataset.alertId)}/status`, { method: 'POST', body: { status: b.dataset.alertStatus, note } }); toast('Alert updated'); fetchAlerts(); }
    catch (err) { toast(err.message, 'err'); }
  });
  applyRoles($('#page-alerts'));
}
async function loadAlerts() {
  if (!S.alerts.rendered) { alertsSkeleton(); S.alerts.rendered = true; }
  await fetchAlerts();
  if (can('alerts.configure')) { fetchRules(); fetchNotifications(); }
}
async function fetchAlerts() {
  const el = $('#alList'); el.innerHTML = '<p class="muted">Loading…</p>';
  let list;
  try { list = await api(`/api/alerts?status=${encodeURIComponent(S.alerts.status)}${S.alerts.kind ? '&kind=' + encodeURIComponent(S.alerts.kind) : ''}`); } catch (e) { el.innerHTML = errBox(e); return; }
  if (!Array.isArray(list) || !list.length) { el.innerHTML = empty('No alerts with this status'); return; }
  const triage = can('alerts.triage');
  el.innerHTML = list.map(a => {
    const m = a.metrics || {};
    const sources = m.sources && typeof m.sources === 'object' ? Object.entries(m.sources).map(([k, v]) => `${k} ${v}`).join(', ') : (m.sources != null ? String(m.sources) : '');
    const actions = triage ? `<div class="inline-form" style="margin-top:.4rem"><label>Note <input class="alNote" placeholder="optional"></label>
      ${a.status !== 'acknowledged' && a.status !== 'resolved' ? `<button type="button" class="btn btn-sm" data-alert-id="${fmt.esc(a.id)}" data-alert-status="acknowledged">Acknowledge</button>` : ''}
      ${a.status !== 'resolved' ? `<button type="button" class="btn btn-sm" data-alert-id="${fmt.esc(a.id)}" data-alert-status="resolved">Resolve</button>` : ''}
      ${a.status !== 'dismissed' ? `<button type="button" class="btn btn-sm" data-alert-id="${fmt.esc(a.id)}" data-alert-status="dismissed">Dismiss</button>` : ''}
      ${a.status !== 'open' ? `<button type="button" class="btn btn-sm" data-alert-id="${fmt.esc(a.id)}" data-alert-status="open">Reopen</button>` : ''}</div>` : '';
    return `<div class="list-item">
      <div class="row between"><div>${sevBadge(a.severity)} <b>${fmt.esc(a.title)}</b> <span class="badge gray">${label(a.kind)}</span>${a.data_scope && a.data_scope !== 'live' ? ' <span class="badge syn">includes demo data</span>' : ''}${(a.flags || []).map(f => `<span class="flag">${fmt.esc(FLAG_TEXT[f] || label(f))}</span>`).join('')}</div><span class="badge rs-${a.status === 'open' ? 'needs_verification' : a.status === 'resolved' ? 'relevant' : 'pending'}">${label(a.status)}</span></div>
      <div class="small" style="margin:.25rem 0">${fmt.esc(a.condition)}</div>
      <div class="metrics"><span>Window <b>${fmt.dt(a.window_from)} – ${fmt.dt(a.window_to)}</b></span>${a.category ? `<span>Category <b>${label(a.category)}</b></span>` : ''}${a.area ? `<span>Area <b>${fmt.esc(a.area)}</b></span>` : ''}${a.department ? `<span>Department <b>${fmt.esc(a.department)}</b></span>` : ''}${a.confidence != null ? `<span>Confidence <b>${fmt.p(a.confidence)}</b></span>` : ''}</div>
      <div class="metrics"><span>Observed <b>${m.observed != null ? fmt.num(m.observed, Number.isInteger(m.observed) ? 0 : 2) : '–'}</b></span><span>Baseline <b>${m.baseline != null ? fmt.num(m.baseline, 2) : '–'}</b></span>${m.zscore != null ? `<span>z <b>${fmt.num(m.zscore, 2)}</b></span>` : ''}<span>n <b>${fmt.n(m.n)}</b></span>${sources ? `<span>Sources <b>${fmt.esc(sources)}</b></span>` : ''}${m.source ? `<span>Source <b>${fmt.esc(m.source)}</b></span>` : ''}${a.occurrences > 1 ? `<span>Seen on <b>${fmt.n(a.occurrences)} days</b></span>` : ''}<span>First seen <b>${fmt.dt(a.first_triggered_at || a.created_at)}</b></span></div>
      ${m.last_error ? `<div class="small muted">${fmt.esc(m.last_error)}</div>` : ''}
      ${(a.evidence_ids || []).length ? `<div class="small" style="margin-top:.3rem">${can('records.read') ? `<button type="button" class="btn btn-sm" data-evidence="${fmt.esc(a.evidence_ids.join(','))}">Open evidence (${fmt.n(a.evidence_ids.length)})</button> ${evidenceChips(a.evidence_ids.slice(0, 6))}` : `${fmt.n(a.evidence_ids.length)} supporting records`}</div>` : ''}
      ${(a.notes || []).length ? `<div class="small muted" style="margin-top:.3rem">${a.notes.map(n => fmt.esc(typeof n === 'string' ? n : `${n.by || ''} ${n.status ? '(' + n.status + ')' : ''}: ${n.note || ''}`)).join('<br>')}</div>` : ''}
      ${actions}
    </div>`;
  }).join('');
}
const RULE_NAMES = { emerging_topic: 'Emerging-topic alert', emerging_topics: 'Emerging-topic detection' };
async function fetchRules() {
  const el = $('#alRules'); if (!el) return;
  el.innerHTML = '<p class="muted">Loading…</p>';
  let rules;
  try { rules = await api('/api/alert-rules'); } catch (e) { el.innerHTML = errBox(e); return; }
  el.innerHTML = rules.map(r => `<form class="rule" data-rule="${fmt.esc(r.id)}">
    <div class="row between"><label class="check"><input type="checkbox" class="ruleEnabled" ${r.enabled ? 'checked' : ''}> <b>${RULE_NAMES[r.id] || label(r.kind)}</b></label><button class="btn btn-sm" type="submit">Save</button></div>
    <div class="small muted">${fmt.esc(r.description || '')}</div>
    <div class="form-grid">${Object.entries(r.params || {}).map(([k, v]) => typeof v === 'boolean' ? `<label class="check"><input type="checkbox" data-param="${fmt.esc(k)}" ${v ? 'checked' : ''}> ${label(k)}</label>` : `<label>${label(k)} <input type="number" step="any" min="0" data-param="${fmt.esc(k)}" value="${fmt.esc(v)}"></label>`).join('')}</div>
  </form>`).join('');
  $$('.rule', el).forEach(form => form.addEventListener('submit', async ev => {
    ev.preventDefault();
    const params = {};
    $$('[data-param]', form).forEach(i => { params[i.dataset.param] = i.type === 'checkbox' ? i.checked : Number(i.value); });
    try { await api(`/api/alert-rules/${encodeURIComponent(form.dataset.rule)}`, { method: 'PUT', body: { enabled: $('.ruleEnabled', form).checked, params } }); toast('Rule saved'); }
    catch (e) { toast(e.message, 'err'); }
  }));
}
async function fetchNotifications() {
  const el = $('#alNotif'); if (!el) return;
  try {
    const n = await api('/api/admin/notifications');
    el.innerHTML = `<form id="notifForm" class="form-grid">
        <label class="check"><input type="checkbox" name="enabled" ${n.enabled ? 'checked' : ''}> Deliver new alerts</label>
        <label>Minimum severity <select name="min_severity">${opts(['low', 'medium', 'high'], label, n.min_severity)}</select></label>
        <label>Webhook URL <input name="webhook_url" value="${fmt.esc(n.webhook_url || '')}" placeholder="https://…"></label>
        <label>Email addresses (comma separated) <input name="email_to" value="${fmt.esc((n.email_to || []).join(', '))}" ${n.smtp_configured ? '' : 'disabled placeholder="needs CIVIC_SMTP_HOST on the server"'}></label>
        <div class="row"><button class="btn btn-primary" type="submit">Save</button><button class="btn" type="button" id="notifTest">Send test</button></div>
      </form>
      <p class="caveat">Messages carry the alert's condition and a link, never source text.</p>
      ${(n.recent || []).length ? `<div class="table-wrap"><table><thead><tr><th>When</th><th>Channel</th><th>Status</th><th>Alert</th></tr></thead><tbody>${n.recent.map(r => `<tr><td class="nowrap">${fmt.dt(r.created_at)}</td><td>${fmt.esc(r.channel)}</td><td>${fmt.esc(r.status)}${r.error ? ` <span class="muted small">${fmt.esc(r.error)}</span>` : ''}</td><td>${fmt.esc(r.title || 'test')}</td></tr>`).join('')}</tbody></table></div>` : ''}`;
    $('#notifForm').addEventListener('submit', async ev => {
      ev.preventDefault(); const f = ev.target;
      try { await api('/api/admin/notifications', { method: 'PUT', body: { enabled: f.enabled.checked, min_severity: f.min_severity.value, webhook_url: f.webhook_url.value.trim(), email_to: f.email_to.value.split(',').map(x => x.trim()).filter(Boolean) } }); toast('Delivery settings saved'); }
      catch (e) { toast(e.message, 'err'); }
    });
    $('#notifTest').addEventListener('click', async () => {
      try { const r = await api('/api/admin/notifications/test', { method: 'POST' }); toast(r.sent ? `Test sent through ${r.sent} channel(s)` : (r.detail || 'Test failed; see the delivery table'), r.sent ? '' : 'err'); fetchNotifications(); }
      catch (e) { toast(e.message, 'err'); }
    });
  } catch (e) { el.innerHTML = errBox(e); }
}

// ================= REPORTS =================
function reportsSkeleton() {
  $('#page-reports').innerHTML = `
    <div class="card">
      <div class="row between">
        <h3>Reports <span class="muted small">daily, weekly and monthly reports run on schedule; generate any other period here</span></h3>
        <div class="row" data-perm="reports.generate">
          <label>Period <select id="rpPeriod">${opts(['daily', 'weekly', 'monthly', 'custom'], label, S.reports.period)}</select></label>
          <span class="header-range" id="rpRange" hidden><label>From <input type="date" id="rpFrom"></label><label>To <input type="date" id="rpTo"></label></span>
          <button type="button" class="btn btn-primary" id="rpGen">Generate now</button>
        </div>
      </div>
      <div id="rpList"></div>
    </div>
    <div class="card" id="rpCompareCard"><h3>Historical comparison <span class="muted small">headline numbers of stored reports</span></h3><div id="rpCompare"></div></div>
    <div class="card">
      <div class="row between"><h3 id="rpTitle">Report viewer</h3><div class="row" id="rpDownloads" hidden><button type="button" class="btn btn-sm" data-format="md">Markdown</button><button type="button" class="btn btn-sm" data-format="html">HTML</button><button type="button" class="btn btn-sm" data-format="pdf">PDF</button></div></div>
      <div id="rpView" class="md">${empty('Select a report')}</div>
    </div>`;
  $('#rpPeriod').addEventListener('change', () => { S.reports.period = $('#rpPeriod').value; $('#rpRange').hidden = S.reports.period !== 'custom'; });
  $('#rpGen').addEventListener('click', async () => {
    const b = $('#rpGen'); b.disabled = true; b.textContent = 'Generating…';
    try {
      const body = S.reports.period === 'custom' ? { date_from: $('#rpFrom').value || null, date_to: $('#rpTo').value || null, data: S.data } : { period: S.reports.period, data: S.data };
      const r = await api('/api/reports/generate', { method: 'POST', body });
      toast('Report generated'); await fetchReports(); if (r && r.id) openReport(r.id);
    } catch (e) { toast(e.message, 'err'); } finally { b.disabled = false; b.textContent = 'Generate now'; }
  });
  $('#rpList').addEventListener('click', e => { const it = e.target.closest('[data-report]'); if (it) openReport(it.dataset.report); });
  $('#rpDownloads').addEventListener('click', e => {
    const b = e.target.closest('[data-format]'); const r = S.reports.current; if (!b || !r) return;
    download(`/api/reports/${r.id}/download?format=${b.dataset.format}`, `civic-report-${r.period}-${String(r.window_to).slice(0, 10)}.${b.dataset.format}`, b);
  });
  applyRoles($('#page-reports'));
  if (S.user.role === 'department_user') $('#rpCompareCard').hidden = true;
}
async function loadReports() {
  if (!S.reports.rendered) { reportsSkeleton(); S.reports.rendered = true; }
  await fetchReports();
}
async function fetchReports() {
  const el = $('#rpList'); el.innerHTML = '<p class="muted">Loading…</p>';
  try {
    const list = await api('/api/reports');
    el.innerHTML = (Array.isArray(list) && list.length) ? `<div class="area-list">${list.map(r => `<button type="button" class="list-btn" data-report="${fmt.esc(r.id)}"><b>${label(r.period)}</b> · ${fmt.date(r.window_from)} – ${fmt.date(r.window_to)}${r.data_scope !== 'live' ? ' <span class="badge syn">includes demo data</span>' : ''}<br><span class="muted small">Generated ${fmt.dt(r.generated_at)} by ${fmt.esc(r.generated_by || 'system')}</span></button>`).join('')}</div>` : empty('No reports yet. Scheduled reports appear here.');
    const c = await api('/api/reports-comparison');
    $('#rpCompare').innerHTML = (c.items || []).length ? `<div class="table-wrap"><table><thead><tr><th>Period</th><th>Window</th><th>Reports</th><th>Negative</th><th>Alerts</th><th>Located</th></tr></thead><tbody>${c.items.slice(0, 20).map(x => `<tr><td>${label(x.period)}</td><td class="nowrap">${fmt.date(x.window_from)} – ${fmt.date(x.window_to)}</td><td>${fmt.n(x.relevant_reports)}</td><td>${fmt.esc(x.negative_share_pct)}</td><td>${fmt.n(x.alerts)}</td><td>${fmt.esc(x.located_pct)}</td></tr>`).join('')}</tbody></table></div>` : empty('Appears once reports exist.');
  } catch (e) { el.innerHTML = errBox(e); }
}
async function openReport(id) {
  const v = $('#rpView'); v.innerHTML = '<p class="muted">Loading report…</p>';
  try {
    const r = await api(`/api/reports/${encodeURIComponent(id)}`);
    S.reports.current = r; $('#rpDownloads').hidden = false;
    $('#rpTitle').textContent = `${label(r.period)} report · ${fmt.date(r.window_from)} – ${fmt.date(r.window_to)}`;
    v.innerHTML = md(r.markdown || '') || empty('Empty report');
    v.scrollIntoView({ block: 'nearest' });
  } catch (e) { v.innerHTML = errBox(e); }
}
function md(src) {
  if (!src) return '';
  const lines = String(src).replace(/\r/g, '').split('\n');
  const inline = s => fmt.esc(s)
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[^*\w])\*([^*\n]+)\*(?!\w)/g, '$1<em>$2</em>')
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
    .replace(/\[?rec:([0-9]+)\]?/g, (m, id) => can('records.read') ? `<button type="button" class="cite" data-rec="${id}">rec:${id}</button>` : `rec:${id}`);
  const table = rows => {
    const cells = r => r.trim().replace(/^\||\|$/g, '').split('|').map(c => c.trim());
    const body = rows.filter(r => !/^\s*\|?\s*:?-{2,}/.test(r));
    if (!body.length) return '';
    const head = cells(body[0]);
    return `<div class="table-wrap"><table><thead><tr>${head.map(h => `<th>${inline(h)}</th>`).join('')}</tr></thead><tbody>${body.slice(1).map(r => `<tr>${cells(r).map(c => `<td>${inline(c)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
  };
  const out = []; let i = 0;
  const isBlock = l => /^(#{1,6}\s|```|\s*\||\s*[-*+]\s+|\s*\d+[.)]\s+|\s*>)/.test(l);
  while (i < lines.length) {
    const l = lines[i];
    if (/^```/.test(l)) { const buf = []; i++; while (i < lines.length && !/^```/.test(lines[i])) { buf.push(lines[i]); i++; } i++; out.push(`<pre><code>${fmt.esc(buf.join('\n'))}</code></pre>`); continue; }
    const h = l.match(/^(#{1,6})\s+(.*)$/); if (h) { const lvl = Math.min(6, h[1].length + 1); out.push(`<h${lvl}>${inline(h[2])}</h${lvl}>`); i++; continue; }
    if (/^\s*\|/.test(l)) { const rows = []; while (i < lines.length && /^\s*\|/.test(lines[i])) { rows.push(lines[i]); i++; } out.push(table(rows)); continue; }
    if (/^\s*[-*+]\s+/.test(l)) { const items = []; while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) { items.push(lines[i].replace(/^\s*[-*+]\s+/, '')); i++; } out.push(`<ul>${items.map(x => `<li>${inline(x)}</li>`).join('')}</ul>`); continue; }
    if (/^\s*\d+[.)]\s+/.test(l)) { const items = []; while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) { items.push(lines[i].replace(/^\s*\d+[.)]\s+/, '')); i++; } out.push(`<ol>${items.map(x => `<li>${inline(x)}</li>`).join('')}</ol>`); continue; }
    if (!l.trim()) { i++; continue; }
    const para = []; while (i < lines.length && lines[i].trim() && !isBlock(lines[i])) { para.push(lines[i]); i++; }
    out.push(`<p>${inline(para.join(' '))}</p>`);
  }
  return out.join('\n');
}

// ================= ANNOTATION =================
function annotationSkeleton() {
  $('#page-annotation').innerHTML = `
    <div class="card">
      <h3>Evaluation sets <span class="muted small">reviewers label real records without seeing the model's answers; the evaluation then scores the model against those labels</span></h3>
      <div id="anSets"></div>
      <form id="anNew" class="form-grid" style="margin-top:.6rem">
        <label>New set name <input name="name" required pattern="[a-z0-9][a-z0-9\\-]{2,48}" placeholder="rmc-pilot-1"></label>
        <label>Records <input name="size" type="number" min="10" max="5000" value="500"></label>
        <label>Purpose <input name="description" placeholder="First evaluation of record"></label>
        <label>&nbsp;<button class="btn btn-primary" type="submit">Draw a stratified sample</button></label>
      </form>
    </div>
    <div class="card" id="anWork"><h3>Labelling</h3><p class="muted small">Choose a set above.</p></div>
    <div class="card" id="anReport" hidden></div>`;
  $('#anNew').addEventListener('submit', async ev => {
    ev.preventDefault(); const f = ev.target;
    try { const r = await api('/api/annotation/sets', { method: 'POST', body: { name: f.elements.name.value.trim(), size: Number(f.size.value), description: f.description.value.trim() } }); toast(`Set created with ${r.tasks} records`); f.reset(); fetchSets(); }
    catch (e) { toast(e.message, 'err'); }
  });
  $('#anSets').addEventListener('click', e => {
    const lab = e.target.closest('[data-label-set]'); if (lab) { S.annotation.set = lab.dataset.labelSet; nextTask(); return; }
    const rep = e.target.closest('[data-report-set]'); if (rep) annotationReport(rep.dataset.reportSet);
  });
}
async function loadAnnotation() {
  if (!S.annotation.rendered) { annotationSkeleton(); S.annotation.rendered = true; }
  await fetchSets();
}
async function fetchSets() {
  const el = $('#anSets');
  try {
    const sets = await api('/api/annotation/sets');
    el.innerHTML = sets.length ? `<div class="table-wrap"><table><thead><tr><th>Set</th><th>Purpose</th><th>Progress</th><th></th></tr></thead><tbody>${sets.map(s => `<tr><td><b>${fmt.esc(s.name)}</b><div class="muted small">by ${fmt.esc(s.created_by || '–')} · ${fmt.date(s.created_at)}</div></td><td class="small">${fmt.esc(s.description || '')}</td><td style="min-width:180px"><div class="progress" role="img" aria-label="${fmt.n(s.labelled)} of ${fmt.n(s.tasks)} labelled"><span style="width:${s.tasks ? Math.round(100 * s.labelled / s.tasks) : 0}%"></span></div><span class="small muted">${fmt.n(s.labelled)} of ${fmt.n(s.tasks)}</span></td><td class="nowrap"><button type="button" class="btn btn-sm btn-primary" data-label-set="${fmt.esc(s.name)}">Label</button> <button type="button" class="btn btn-sm" data-report-set="${fmt.esc(s.name)}">Results</button></td></tr>`).join('')}</tbody></table></div>` : empty('No evaluation set yet. Draw the first one below; 500 records across languages is a good start.');
  } catch (e) { el.innerHTML = errBox(e); }
}
async function nextTask() {
  const el = $('#anWork'); el.innerHTML = '<p class="muted">Loading…</p>';
  try {
    const d = await api(`/api/annotation/sets/${encodeURIComponent(S.annotation.set)}/next`);
    const t = d.task; S.annotation.task = t;
    if (!t) { el.innerHTML = `<h3>Labelling ${fmt.esc(S.annotation.set)}</h3>${empty('You have labelled every record in this set. Thank you.')}`; fetchSets(); return; }
    const url = safeUrl(t.source_url);
    el.innerHTML = `<h3>Labelling ${fmt.esc(S.annotation.set)} <span class="muted small">record ${fmt.n(t.position + 1)}; the model's answers are hidden on purpose</span></h3>
      <div class="small muted">${fmt.esc(t.source_id)} · ${fmt.dt(t.published_at)}${url ? ` · <a href="${fmt.esc(url)}" target="_blank" rel="noopener noreferrer">source ↗</a>` : ''}</div>
      <div class="annot-text">${fmt.esc(t.content_text)}</div>
      <form id="anForm">
        <fieldset class="row" style="border:0;padding:0"><legend class="small muted">Is this a civic-service matter in or around Rajkot?</legend>
          <label class="check"><input type="radio" name="relevant" value="yes" required> Yes</label><label class="check"><input type="radio" name="relevant" value="no"> No</label></fieldset>
        <div class="form-grid">
          <label>Language <select name="language" required><option value="">Choose…</option>${opts(Object.keys(LANGS), k => LANGS[k])}</select></label>
          <label class="an-civic">Category <select name="primary_category"><option value="">Choose…</option>${opts(catList(false))}</select></label>
          <label class="an-civic">Issue type (optional) <select name="issue_type"><option value="">–</option></select></label>
          <label class="an-civic">Sentiment <select name="sentiment"><option value="">Choose…</option>${opts(SENTIMENTS)}</select></label>
          <label class="an-civic">Intent <select name="intent"><option value="">Choose…</option>${opts(INTENTS)}</select></label>
          <label class="an-civic">Kind of text (optional) <select name="content_type"><option value="">–</option>${opts(contentTypes())}</select></label>
          <label class="an-civic">Places named (comma separated, optional) <input name="locations" placeholder="Kalawad Road, Mavdi"></label>
        </div>
        <div id="anErr" class="err" role="alert"></div>
        <div class="row" style="margin-top:.5rem"><button class="btn btn-primary" type="submit">Save and next</button></div>
      </form>`;
    const f = $('#anForm');
    f.primary_category.addEventListener('change', () => { f.issue_type.innerHTML = '<option value="">–</option>' + opts(issueList(f.primary_category.value)); });
    const syncCivic = () => { const civic = f.relevant.value !== 'no'; $$('.an-civic', f).forEach(x => { x.hidden = !civic; }); };
    $$('input[name=relevant]', f).forEach(r => r.addEventListener('change', syncCivic));
    f.addEventListener('submit', async ev => {
      ev.preventDefault();
      const labels = { relevant: f.relevant.value === 'yes', language: f.language.value };
      if (labels.relevant) {
        ['primary_category', 'issue_type', 'sentiment', 'intent', 'content_type'].forEach(k => { if (f[k].value) labels[k] = f[k].value; });
        labels.locations = f.locations.value.split(',').map(x => x.trim()).filter(Boolean);
      }
      try { await api(`/api/annotation/sets/${encodeURIComponent(S.annotation.set)}/${t.record_id}`, { method: 'POST', body: { labels } }); nextTask(); fetchSets(); }
      catch (e) { $('#anErr').textContent = e.message; }
    });
    const first = $('input[name=relevant]', f); if (first) first.focus();
  } catch (e) { el.innerHTML = errBox(e); }
}
async function annotationReport(name) {
  const el = $('#anReport'); el.hidden = false; el.innerHTML = '<p class="muted">Loading…</p>';
  try {
    const r = await api(`/api/annotation/sets/${encodeURIComponent(name)}/report`);
    const m = r.model_vs_gold || {}; const o = m.overall;
    el.innerHTML = `<h3>Results for ${fmt.esc(name)}</h3>
      <p class="small">Annotators: ${Object.entries(r.annotators || {}).map(([k, v]) => `${fmt.esc(k)} ${fmt.n(v)}`).join(', ') || 'none yet'} · labelled twice: ${fmt.n(r.double_labelled)}</p>
      ${Object.entries(r.agreement || {}).map(([pair, a]) => `<p class="small"><b>${fmt.esc(pair)}</b> on ${fmt.n(a.records)} records: Cohen's kappa ${Object.entries(a.kappa).map(([k, v]) => `${label(k)} ${fmt.num(v)}`).join(' · ')} · relevance ${fmt.num(a.relevance_kappa)}</p>`).join('')}
      ${o ? `<h4>Model against these labels</h4><div class="table-wrap"><table><thead><tr><th>Slice</th><th>Category F1 / acc</th><th>Sentiment F1 / acc</th><th>Intent F1 / acc</th><th>Language acc</th><th>Relevance F1</th><th>n</th></tr></thead><tbody>${f1Row('Overall', o)}${Object.entries(m.by_language || {}).map(([k, v]) => f1Row(LANGS[k] || label(k), v)).join('')}</tbody></table></div>` : empty('Results appear once records are labelled.')}`;
  } catch (e) { el.innerHTML = errBox(e); }
}
function f1Row(name, m) {
  m = m || {};
  const pair = (f, a) => `${fmt.num(f)}${a != null ? ` <span class="muted small">/ ${fmt.pct(a)}</span>` : ''}`;
  return `<tr><td>${fmt.esc(name)}</td><td>${pair(m.category_macro_f1, m.category_accuracy)}</td><td>${pair(m.sentiment_macro_f1, m.sentiment_accuracy)}</td><td>${pair(m.intent_macro_f1, m.intent_accuracy)}</td><td>${fmt.pct(m.language_accuracy)}</td><td>${fmt.num(m.relevance_f1)}</td><td>${fmt.n(m.n)}</td></tr>`;
}

// ================= ADMIN =================
function adminSkeleton() {
  $('#page-admin').innerHTML = `
    <h2>Administration</h2>
    <div class="grid">
      <div class="card wide" data-perm="kpis.read"><h3>Pilot indicators <span class="muted small">PRD section 14, computed from live data</span></h3><div id="adKpis"></div></div>
      <div class="card wide" data-perm="admin">
        <div class="row between"><h3>Data sources</h3><div class="row"><input type="file" id="csvFile" accept=".csv,.jsonl" aria-label="Approved dataset file"><button type="button" class="btn btn-sm" id="csvUpload">Upload approved CSV / JSONL</button></div></div>
        <div id="adSources"></div>
        <div id="adSourceDetail"></div>
        <div class="row" style="margin-top:.6rem">
          <span class="small muted">Run pipeline:</span>
          <div class="steps">${['ingest', 'analyze', 'alerts', 'emerging', 'summaries'].map(s => `<label><input type="checkbox" class="plStep" value="${s}" checked> ${s}</label>`).join('')}</div>
          <button type="button" class="btn btn-sm btn-primary" id="plRun">Run</button>
          <span class="small muted" style="margin-left:.8rem">Re-label with the current prompt version:</span>
          <button type="button" class="btn btn-sm" id="reanStale">Re-analyse stale <span id="staleN" class="muted small"></span></button>
        </div>
        <details style="margin-top:.6rem"><summary class="small">Add a feed source (RSS / Atom)</summary>
          <form id="srcForm" class="form-grid" style="margin-top:.5rem">
            <label>Source id <input name="id" placeholder="e.g. rmc-notices" pattern="[a-z0-9][a-z0-9\\-]{2,40}" required></label>
            <label>Name <input name="name" placeholder="RMC press notices" required></label>
            <label>Kind <select name="kind">${opts(['news', 'social', 'video', 'forum'])}</select></label>
            <label>Language hint <select name="lang">${opts(['', 'en', 'gu', 'hi'], v => v || 'auto')}</select></label>
            <label>Keep only items matching (regex, optional) <input name="must_match" placeholder="rajkot|રાજકોટ|RMC"></label>
            <label>Feed URLs, one per line <textarea name="feeds" rows="3" required placeholder="https://example.org/feed.xml"></textarea></label>
            <label>&nbsp;<button class="btn btn-primary" type="submit">Add source</button></label>
          </form></details>
      </div>
      <div class="card wide" data-perm="evaluation.read"><h3>Model evaluation</h3><div id="adEval"></div></div>
      <div class="card" data-perm="admin"><h3>System health</h3><div id="adHealthStrip" class="row" style="margin-bottom:.5rem"></div><div id="adJobs"></div><details class="data-table"><summary>Raw health document</summary><pre class="json" id="adHealth"></pre></details></div>
      <div class="card" data-perm="admin"><h3>Backups <span class="muted small">nightly; the drill restores into a throw-away database</span></h3><div id="adBackups"></div></div>
      <div class="card" data-perm="admin"><h3>Retention and deletion</h3><div id="adRetention"></div></div>
      <div class="card" data-perm="admin"><h3>Maps and demo data</h3><div id="adSettings"></div></div>
      <div class="card wide" data-perm="admin"><h3>Users and roles</h3><div id="adUsers"></div>
        <form id="userForm" class="form-grid" style="margin-top:.6rem">
          <label>Username <input name="username" required autocomplete="off"></label>
          <label>Temporary password <input name="password" type="password" required minlength="10" autocomplete="new-password"></label>
          <label>Role <select name="role">${opts(['viewer', 'department_user', 'analyst', 'municipal_admin', 'admin'])}</select></label>
          <label>Department <select name="department"><option value="">–</option>${opts(deptNames(), x => x)}</select></label>
          <label>&nbsp;<button class="btn btn-primary" type="submit">Create user</button></label>
        </form></div>
      <div class="card wide" data-perm="admin"><h3>Taxonomy <span class="muted small">civic categories, issue types and the department each category belongs to</span></h3><div id="adTaxonomy"></div></div>
      <div class="card wide" data-perm="audit.read">
        <div class="row between"><h3>Audit log</h3><div class="row"><span id="adAuditChain"></span><button type="button" class="btn btn-sm" id="auVerify">Verify chain</button><button type="button" class="btn btn-sm" id="auExport">Export CSV</button></div></div>
        <div class="inline-form" style="margin-bottom:.5rem"><label>Actor <input id="auActor"></label><label>Action contains <input id="auAction" placeholder="export, review, login…"></label><button type="button" class="btn btn-sm" id="auApply">Filter</button></div>
        <div id="adAudit"></div></div>
    </div>`;
  const root = $('#page-admin');
  applyRoles(root);
  if (can('admin')) wireAdmin(root);
  if (can('audit.read')) {
    $('#auApply').addEventListener('click', fetchAudit);
    $('#auExport').addEventListener('click', e => download('/api/admin/audit.csv', 'civic-audit.csv', e.currentTarget));
    $('#auVerify').addEventListener('click', async () => {
      try { const v = await api('/api/admin/audit/verify'); $('#adAuditChain').innerHTML = v.ok ? `<span class="ok-note">Chain intact: ${fmt.n(v.checked)} entries checked</span>` : `<span class="err">Broken at entry ${fmt.esc(v.broken_at)}: ${fmt.esc(v.reason)}</span>`; }
      catch (e) { toast(e.message, 'err'); }
    });
  }
}
function wireAdmin(root) {
  $('#csvUpload').addEventListener('click', async () => {
    const f = $('#csvFile').files[0]; if (!f) { toast('Choose a file first', 'err'); return; }
    const fd = new FormData(); fd.append('file', f);
    try { const r = await api('/api/sources/csv/upload', { method: 'POST', body: fd }); toast(`Ingested ${fmt.n(r.ingested)} records; ${fmt.n(r.duplicates)} duplicates; ${fmt.n(r.skipped)} rows skipped`); S.sources = null; fetchSources(); }
    catch (e) { toast(e.message, 'err'); }
  });
  $('#plRun').addEventListener('click', async () => {
    const steps = $$('.plStep', root).filter(c => c.checked).map(c => c.value);
    try { await api('/api/pipeline/run', { method: 'POST', body: { steps } }); toast('Pipeline started: ' + steps.join(', ')); }
    catch (e) { toast(e.message, 'err'); }
  });
  $('#reanStale').addEventListener('click', async () => {
    try { await api('/api/admin/reanalyze', { method: 'POST', body: { scope: 'stale', limit: 2000 } }); toast('Re-analysis started in the background'); }
    catch (e) { toast(e.message, 'err'); }
  });
  $('#adSources').addEventListener('click', async e => {
    const run = e.target.closest('[data-run-source]');
    if (run) {
      run.disabled = true;
      try { const r = await api(`/api/sources/${encodeURIComponent(run.dataset.runSource)}/run`, { method: 'POST' }); toast(`${r.source || ''}: ${r.status || r.skipped || 'done'}${r.inserted != null ? `, ${r.inserted} new` : ''}`); S.sources = null; fetchSources(); }
      catch (err) { toast(err.message, 'err'); run.disabled = false; }
      return;
    }
    const tog = e.target.closest('[data-toggle-source]');
    if (tog) {
      try { await api(`/api/sources/${encodeURIComponent(tog.dataset.toggleSource)}`, { method: 'PUT', body: { enabled: tog.dataset.enabled !== '1' } }); toast('Source updated'); S.sources = null; fetchSources(); }
      catch (err) { toast(err.message, 'err'); }
      return;
    }
    const det = e.target.closest('[data-source-detail]');
    if (det) sourceDetail(det.dataset.sourceDetail);
  });
  $('#srcForm').addEventListener('submit', async ev => {
    ev.preventDefault();
    const sf = ev.target; const fd = new FormData(sf);
    const feeds = String(fd.get('feeds') || '').split(/\n+/).map(x => x.trim()).filter(Boolean).map(url => ({ url, lang: fd.get('lang') || null, must_match: fd.get('must_match') || null }));
    try {
      await api('/api/sources', { method: 'POST', body: { id: fd.get('id'), name: fd.get('name'), kind: fd.get('kind'), config: { type: 'rss', feeds }, note: 'Added from the dashboard' } });
      toast('Source added'); sf.reset(); S.sources = null; fetchSources();
    } catch (e) { toast(e.message, 'err'); }
  });
  $('#userForm').addEventListener('submit', async ev => {
    ev.preventDefault(); const f = ev.target;
    try { await api('/api/admin/users', { method: 'POST', body: { username: f.username.value.trim(), password: f.password.value, role: f.role.value, department: f.department.value || null } }); toast('User created; they choose their own password at first sign-in'); f.reset(); fetchUsers(); }
    catch (e) { toast(e.message, 'err'); }
  });
}
async function loadAdmin() {
  if (!S.admin.rendered) { adminSkeleton(); S.admin.rendered = true; }
  const jobs = [];
  if (can('kpis.read')) jobs.push(fetchKpis());
  if (can('evaluation.read')) jobs.push(fetchEval());
  if (can('audit.read')) jobs.push(fetchAudit());
  if (can('admin')) jobs.push(fetchSources(), fetchAdminHealth(), fetchBackups(), fetchRetention(), fetchSettings(), fetchUsers(), fetchTaxonomy());
  await Promise.allSettled(jobs);
}
const rateCell = (x, target) => x == null ? '<span class="muted">not measured yet</span>' : `${fmt.pct(x, 1)}${target != null ? (x >= target ? ' <span class="ok-note">meets target</span>' : ' <span class="flag">below target</span>') : ''}`;
async function fetchKpis() {
  const el = $('#adKpis');
  try {
    const k = await api('/api/admin/kpis');
    const c = k.classification || {}, t = k.evidence_traceability || {}, f = k.freshness || {}, ap = k.alert_precision || {}, cr = k.correction_rate || {}, gp = k.geographic_precision || {}, ad = k.adoption || {}, rel = k.reliability || {}, av = k.availability || {};
    const real = (c.real_data_test || {}).overall || {};
    const row = (name, value, how) => `<tr><td>${fmt.esc(name)}</td><td>${value}</td><td class="small muted">${fmt.esc(how)}</td></tr>`;
    el.innerHTML = `<div class="table-wrap"><table><thead><tr><th>Indicator</th><th>Now</th><th>How it is measured</th></tr></thead><tbody>
      ${row('Issue classification macro-F1', `${fmt.num(c.category_macro_f1)} labelled set${real.category_macro_f1 != null ? ` · ${fmt.num(real.category_macro_f1)} real records` : ''}`, 'Latest evaluation. Real records are AI-annotated until reviewers build a set.')}
      ${row('Sentiment macro-F1', `${fmt.num(c.sentiment_macro_f1)} labelled set${real.sentiment_macro_f1 != null ? ` · ${fmt.num(real.sentiment_macro_f1)} real records` : ''}`, 'Latest evaluation; per-language results below.')}
      ${row('Intent macro-F1', fmt.num(c.intent_macro_f1), 'Latest evaluation.')}
      ${row('Language identification accuracy', fmt.pct(c.language_accuracy), 'Latest evaluation; per language below.')}
      ${row('Geographic precision', gp.precision == null ? '<span class="muted">not measured yet</span>' : `${fmt.pct(gp.precision, 1)} of ${fmt.n(gp.checked)} checked`, 'Confirmed over confirmed plus rejected location assignments.')}
      ${row('Alert precision', ap.precision == null ? '<span class="muted">not measured yet</span>' : `${fmt.pct(ap.precision, 1)} of ${fmt.n(ap.reviewed)} reviewed`, 'Acknowledged or resolved over all reviewed alerts; automatic clears are not a verdict.')}
      ${row('Evidence traceability', t.rate == null ? '–' : `${fmt.pct(t.rate, 1)} of ${fmt.n(t.audited)} findings`, 'Alerts, topics and summaries whose supporting records still exist.')}
      ${row('Data freshness', f.ingest_to_dashboard_p95_min == null ? '–' : `ingest to dashboard p50 ${fmt.num(f.ingest_to_dashboard_p50_min, 1)} min, p95 ${fmt.num(f.ingest_to_dashboard_p95_min, 1)} min${f.publication_to_dashboard_p95_min != null ? `; publication to dashboard p50 ${fmt.num(f.publication_to_dashboard_p50_min, 0)} min, p95 ${fmt.num(f.publication_to_dashboard_p95_min, 0)} min` : ''}`, `Last ${f.days} days, ${fmt.n(f.records)} records; target p95 under ${f.target_p95_min} min.`)}
      ${row('Reviewer correction rate', cr.rate == null ? '<span class="muted">not measured yet</span>' : `${fmt.pct(cr.rate, 1)} of ${fmt.n(cr.reviewed)} reviewed`, 'Records whose labels a reviewer changed or rejected.')}
      ${row('User adoption', `${fmt.n(ad.active_users)} active of ${fmt.n(ad.registered_users)} accounts`, `Last ${ad.days} days, from the audit log.`)}
      ${row('Processing reliability', rateCell(rel.success_rate, rel.target), `${fmt.n(rel.analysed)} analysed, ${fmt.n(rel.processing_failures)} failed on the record itself, ${fmt.n(rel.infrastructure_failures)} waiting on an outage. Target 99%.`)}
      ${row('Availability', rateCell(av.availability, av.target), av.samples ? `${fmt.n(av.samples)} of ${fmt.n(av.expected)} five-minute heartbeats since ${fmt.date(av.since)}. Target 99%.` : 'Heartbeats start with the service.')}
      </tbody></table></div><p class="muted small">${fmt.esc(k.note || '')}</p>`;
  } catch (e) { el.innerHTML = errBox(e); }
}
const statusBadge = s => {
  const ok = s === 'ok', warn = ['partial', 'empty', 'needs_credentials', 'cooldown'].includes(s);
  return `<span class="badge ${ok ? 'ok' : warn ? 'gray' : s ? 'bad' : 'gray'}">${fmt.esc(label(s || 'not run'))}</span>`;
};
async function fetchSources() {
  const el = $('#adSources'); if (!el) return; el.innerHTML = '<p class="muted">Loading…</p>';
  try {
    S.sources = await api('/api/sources');
    const list = S.sources || [];
    el.innerHTML = list.length ? `<div class="table-wrap"><table><thead><tr><th>Source</th><th>Kind</th><th>Enabled</th><th>Last run</th><th>Health</th><th>New</th><th>Records</th><th>Failed runs 24 h</th><th></th></tr></thead><tbody>
      ${list.map(s => `<tr><td><b>${fmt.esc(s.name || s.id)}</b><div class="muted small">${fmt.esc(s.id)}</div><div class="muted small">${fmt.esc(s.note || '')}</div>${s.last_error ? `<div class="small" style="color:var(--danger)">${fmt.esc(fmt.trunc(s.last_error, 180))}</div>` : ''}</td><td>${fmt.esc(s.kind)}</td><td>${s.enabled ? '<span class="badge ok">on</span>' : '<span class="badge gray">off</span>'}</td><td class="nowrap">${fmt.dt(s.last_run)}</td><td>${statusBadge(s.last_status)}</td><td>${fmt.n(s.last_count)}</td><td>${fmt.n(s.records)}</td><td>${fmt.n(s.errors_24h)}</td>
        <td class="nowrap"><button type="button" class="btn btn-sm" data-run-source="${fmt.esc(s.id)}">Run</button> <button type="button" class="btn btn-sm" data-toggle-source="${fmt.esc(s.id)}" data-enabled="${s.enabled ? '1' : '0'}">${s.enabled ? 'Disable' : 'Enable'}</button> <button type="button" class="btn btn-sm" data-source-detail="${fmt.esc(s.id)}">Details</button></td></tr>`).join('')}
      </tbody></table></div>` : empty('No sources configured');
  } catch (e) { el.innerHTML = errBox(e); }
}
async function sourceDetail(id) {
  const el = $('#adSourceDetail'); el.innerHTML = '<p class="muted">Loading…</p>';
  try {
    const d = await api(`/api/sources/${encodeURIComponent(id)}/runs?limit=10`);
    const src = (S.sources || []).find(s => s.id === id) || {};
    el.innerHTML = `<div class="card" style="margin-top:.6rem;box-shadow:none"><div class="row between"><h4>${fmt.esc(src.name || id)}</h4><form id="srcRet" class="inline-form"><label>Retention for this source (days) <input name="days" type="number" min="1" max="3650" value="${fmt.esc((src.config || {}).retention_days || '')}" placeholder="default"></label><button class="btn btn-sm" type="submit">Set</button></form></div>
      <h4>Feeds</h4>${d.feeds.length ? `<div class="table-wrap"><table><thead><tr><th>Feed</th><th>Last status</th><th>Failures in a row</th><th>Last success</th><th>Next try</th></tr></thead><tbody>${d.feeds.map(f => `<tr><td class="small" style="overflow-wrap:anywhere">${fmt.esc(fmt.trunc(f.url, 90))}</td><td>${fmt.esc(f.last_status || '–')}${f.last_error ? `<div class="muted small">${fmt.esc(fmt.trunc(f.last_error, 120))}</div>` : ''}</td><td>${fmt.n(f.consecutive_failures)}</td><td class="nowrap">${fmt.dt(f.last_ok)}</td><td class="nowrap">${fmt.dt(f.next_allowed_at)}</td></tr>`).join('')}</tbody></table></div>` : empty('No feed state yet')}
      <h4 style="margin-top:.5rem">Recent runs</h4>${d.runs.length ? `<div class="table-wrap"><table><thead><tr><th>Started</th><th>Health</th><th>Fetched</th><th>New</th><th>Duplicates</th><th>Error</th></tr></thead><tbody>${d.runs.map(r => `<tr><td class="nowrap">${fmt.dt(r.started_at)}</td><td>${statusBadge(r.status)}</td><td>${fmt.n(r.fetched)}</td><td>${fmt.n(r.inserted)}</td><td>${fmt.n(r.duplicates)}</td><td class="small">${fmt.esc(fmt.trunc(r.error || '', 140))}</td></tr>`).join('')}</tbody></table></div>` : empty('Not run yet')}</div>`;
    $('#srcRet').addEventListener('submit', async ev => {
      ev.preventDefault(); const days = Number(ev.target.days.value); if (!days) return;
      try { await api(`/api/sources/${encodeURIComponent(id)}`, { method: 'PUT', body: { retention_days: days } }); toast('Retention set; this source\'s records are re-stamped'); S.sources = null; fetchSources(); }
      catch (e) { toast(e.message, 'err'); }
    });
  } catch (e) { el.innerHTML = errBox(e); }
}
async function fetchEval() {
  const el = $('#adEval'); el.innerHTML = '<p class="muted">Loading…</p>';
  try {
    const e = await api('/api/eval');
    if (!e || e.available === false) { el.innerHTML = empty('No evaluation yet; run python -m civic eval.'); return; }
    const g = e.gates || {};
    const gate = (ok, text) => `<span class="badge ${ok ? 'ok' : 'bad'} gate">${ok ? '✓' : '✗'} ${fmt.esc(text)}</span>`;
    const by = e.by_language || {};
    const test = (e.sets || {})['rajkot-silver-test'] || {};
    const head = '<thead><tr><th>Slice</th><th>Category F1 / acc</th><th>Sentiment F1 / acc</th><th>Intent F1 / acc</th><th>Lang acc</th><th>Relevance F1</th><th>n</th></tr></thead>';
    const ra = e.reviewer_agreement || {};
    el.innerHTML = `<div class="warn-note"><b>Deployment status:</b> ${fmt.esc(e.deployment_status || '')}</div>
      ${test.n ? `<h4>Real Rajkot records, labelled blind by an AI annotator (held-out half)</h4>
        <div class="row" style="margin-bottom:.4rem">${gate(!!(test.gates || {}).category_gate_0_80, 'Category macro-F1 ≥ 0.80')} ${gate(!!(test.gates || {}).sentiment_gate_0_75, 'Sentiment macro-F1 ≥ 0.75')}</div>
        <div class="table-wrap"><table>${head}<tbody>${f1Row('Overall', test.overall)}${Object.entries(test.by_language || {}).map(([k, v]) => f1Row(LANGS[k] || label(k), v)).join('')}</tbody></table></div>
        <p class="muted small">Relevance precision ${fmt.num(test.overall.relevance_precision)}, recall ${fmt.num(test.overall.relevance_recall)}. Issue type accuracy ${fmt.pct(test.overall.issue_type_accuracy)}; kind of text ${fmt.pct(test.overall.content_type_accuracy)}.</p>` : ''}
      <h4 style="margin-top:.6rem">Labelled synthetic set</h4>
      <div class="row" style="margin-bottom:.4rem">${gate(!!g.category_gate_0_80, 'Category macro-F1 ≥ 0.80')} ${gate(!!g.sentiment_gate_0_75, 'Sentiment macro-F1 ≥ 0.75')}</div>
      <div class="table-wrap"><table>${head}<tbody>${f1Row('Overall', Object.assign({ n: e.n }, e.overall || {}))}${Object.keys(by).map(k => f1Row(LANGS[k] || label(k), by[k])).join('')}${e.romanized ? f1Row('Romanised gu/hi', e.romanized) : ''}${Object.entries(e.by_content_type || {}).map(([k, v]) => f1Row(label(k), v)).join('')}</tbody></table></div>
      <p class="muted small">Generated ${fmt.dt(e.generated_at)}${e.overall && e.overall.sentiment_macro_f1_strict != null ? ` · strict five-label sentiment F1 ${fmt.num(e.overall.sentiment_macro_f1_strict)}` : ''}. ${fmt.esc(e.scoring || '')}. ${fmt.esc(e.note || '')}</p>
      <h4 style="margin-top:.6rem">Model against reviewers</h4>${ra.reviews ? `<div class="table-wrap"><table><thead><tr><th>Field</th><th>Kept</th><th>Changed</th><th>Agreement</th></tr></thead><tbody>${Object.entries(ra.agreement || {}).map(([k, v]) => `<tr><td>${label(k)}</td><td>${fmt.n(v.kept)}</td><td>${fmt.n(v.changed)}</td><td>${fmt.pct(v.rate)}</td></tr>`).join('')}</tbody></table></div>` : '<p class="muted small">Appears once analysts verify records in the Issue Explorer.</p>'}`;
  } catch (err) { el.innerHTML = errBox(err); }
}
async function fetchAdminHealth() {
  renderHealth('#adHealthStrip');
  try {
    const h = await api('/api/health');
    $('#adHealth').textContent = JSON.stringify(h, null, 2);
    const sn = $('#staleN'); if (sn) sn.textContent = h.stale_analyses != null ? `(${fmt.n(h.stale_analyses)})` : '';
    const jobs = Object.entries(h.jobs_last || {});
    $('#adJobs').innerHTML = `<p class="small muted">Prompt version ${fmt.esc(h.prompt_version)} · up ${fmt.num((h.uptime_s || 0) / 3600, 1)} h · analysis failures ${fmt.n(h.analysis_failures)} · running: ${fmt.esc((h.jobs_running || []).join(', ') || 'none')}</p>` + (jobs.length ? `<div class="table-wrap"><table><thead><tr><th>Job</th><th>Last run</th><th>Result</th></tr></thead><tbody>${jobs.map(([k, v]) => `<tr><td>${fmt.esc(k)}</td><td class="nowrap">${fmt.dt(v.at)}</td><td>${v.ok ? `ok, ${fmt.num(v.seconds, 1)} s` : `<span class="flag">failed</span> ${fmt.esc(v.error || '')}`}</td></tr>`).join('')}</tbody></table></div>` : '');
  } catch (e) { $('#adHealth').textContent = e.message; }
}
async function fetchBackups() {
  const el = $('#adBackups');
  try {
    const b = await api('/api/admin/backups');
    const lb = b.last_backup || {}, ld = b.last_restore_drill || {};
    el.innerHTML = `<p class="small">${lb.ok ? `Last backup <b>${fmt.esc(lb.file)}</b>, ${fmt.num((lb.bytes || 0) / 1048576, 1)} MB, ${fmt.dt(lb.at)}` : (lb.error ? `<span class="flag">Last backup failed</span> ${fmt.esc(lb.error)}` : 'No backup yet.')}</p>
      <p class="small">${ld.at ? `Last restore drill ${fmt.dt(ld.at)}: ${ld.ok ? '<span class="ok-note">row counts match</span>' : `<span class="flag">failed</span> ${fmt.esc(ld.error || JSON.stringify(ld.mismatches || {}))}`}${ld.seconds ? `, ${fmt.num(ld.seconds, 0)} s` : ''}` : 'No restore drill yet.'}</p>
      <div class="row"><button type="button" class="btn btn-sm" id="bkRun">Back up now</button><button type="button" class="btn btn-sm" id="bkDrill">Run restore drill</button></div>
      <p class="muted small">${fmt.n((b.files || []).length)} backups kept on this machine (newest ${fmt.n(b.keep)}). Copy them off the machine: see the runbook.</p>`;
    $('#bkRun').addEventListener('click', async e => { e.target.disabled = true; try { const r = await api('/api/admin/backups/run', { method: 'POST' }); toast(r.ok ? 'Backup taken' : 'Backup failed: ' + r.error, r.ok ? '' : 'err'); fetchBackups(); } catch (err) { toast(err.message, 'err'); e.target.disabled = false; } });
    $('#bkDrill').addEventListener('click', async e => { e.target.disabled = true; try { const r = await api('/api/admin/backups/drill', { method: 'POST' }); toast(r.ok ? 'Restore drill passed' : 'Restore drill failed', r.ok ? '' : 'err'); fetchBackups(); } catch (err) { toast(err.message, 'err'); e.target.disabled = false; } });
  } catch (e) { el.innerHTML = errBox(e); }
}
async function fetchRetention() {
  const el = $('#adRetention'); el.innerHTML = '<p class="muted">Loading…</p>';
  try {
    const [r, reg] = await Promise.all([api('/api/admin/retention'), api('/api/admin/deletions')]);
    el.innerHTML = `<form id="retForm" class="inline-form"><label>Default retention (days) <input id="retDays" type="number" min="1" max="3650" value="${fmt.esc(r.days)}"></label><button class="btn btn-sm" type="submit">Save</button></form>
      <p class="muted small">Last purge ${fmt.dt(r.last_purge)} · ${fmt.n(r.purged)} records purged so far · next expiry ${fmt.date(r.next_expiry)}. ${Object.keys(r.per_source || {}).length ? `Sources with their own period: ${Object.entries(r.per_source).map(([k, v]) => `${fmt.esc(k)} ${fmt.n(v)} d`).join(', ')}.` : 'Set a source\'s own period in its Details.'}</p>
      <h4 style="margin-top:.5rem">Deletion request</h4>
      <form id="delForm" class="form-grid"><label>By <select name="kind"><option value="url">Source URL</option><option value="record">Record id</option><option value="source">Whole source</option></select></label><label>Reference <input name="reference" required></label><label>Reason (for the register) <input name="reason" required></label><label>&nbsp;<button class="btn btn-sm btn-danger" type="submit">Erase</button></label></form>
      <details class="data-table"><summary>Deletion register (${fmt.n(reg.length)})</summary><div class="table-wrap"><table><thead><tr><th>When</th><th>Kind</th><th>Reference</th><th>Reason</th><th>By</th><th>Records</th></tr></thead><tbody>${reg.map(d => `<tr><td class="nowrap">${fmt.dt(d.created_at)}</td><td>${fmt.esc(d.kind)}</td><td class="small" style="overflow-wrap:anywhere">${fmt.esc(fmt.trunc(d.reference, 60))}</td><td class="small">${fmt.esc(d.reason)}</td><td>${fmt.esc(d.requested_by)}</td><td>${fmt.n(d.affected)}</td></tr>`).join('')}</tbody></table></div></details>`;
    $('#retForm').addEventListener('submit', async ev => {
      ev.preventDefault();
      try { await api('/api/admin/retention', { method: 'PUT', body: { days: Number($('#retDays').value) } }); toast('Retention updated'); fetchRetention(); }
      catch (e) { toast(e.message, 'err'); }
    });
    $('#delForm').addEventListener('submit', async ev => {
      ev.preventDefault(); const f = ev.target; const body = { kind: f.kind.value, reference: f.reference.value.trim(), reason: f.reason.value.trim() };
      if (body.kind === 'source') { const c = window.prompt(`This erases every record of "${body.reference}". Type the source id to confirm:`, ''); if (c === null) return; body.confirm = c; }
      try { const r2 = await api('/api/admin/deletions', { method: 'POST', body }); toast(`${fmt.n(r2.erased)} records erased`); fetchRetention(); }
      catch (e) { toast(e.message, 'err'); }
    });
  } catch (e) { el.innerHTML = errBox(e); }
}
async function fetchSettings() {
  const el = $('#adSettings');
  try {
    const s = await api('/api/admin/settings');
    el.innerHTML = `<form id="wardForm" class="inline-form"><label>Official ward boundaries (GeoJSON) <input type="file" name="file" accept=".json,.geojson"></label><button class="btn btn-sm" type="submit">Upload</button></form>
      <p class="muted small">Polygons appear on the map and each locality is assigned its ward.</p>
      <label class="check" style="margin-top:.5rem"><input type="checkbox" id="includeSyn" ${s.include_synthetic ? 'checked' : ''}> Include the demo set in background alerts, topics and summaries</label>
      <p class="muted small">Off by default, so that a demonstration can never be read as RMC statistics. Anything computed while it is on is marked.</p>
      <p class="muted small">Environment: ${fmt.esc(s.env)} · timezone ${fmt.esc(s.timezone)} · ingest every ${fmt.n(s.ingest_every_min)} min · analysis every ${fmt.n(s.analyze_every_min)} min · alerts every ${fmt.n(s.trends_every_min)} min · summaries every ${fmt.n(s.summary_every_min)} min · reports at ${fmt.n(s.report_daily_hour)}:00.</p>`;
    $('#wardForm').addEventListener('submit', async ev => {
      ev.preventDefault(); const file = ev.target.file.files[0]; if (!file) { toast('Choose a GeoJSON file first', 'err'); return; }
      const fd = new FormData(); fd.append('file', file);
      try { const r = await api(`/api/admin/wards?source=${encodeURIComponent(file.name)}`, { method: 'POST', body: fd }); toast(`${r.wards} wards loaded; ${r.places_assigned} of ${r.places} places assigned`); S.geo.rendered = false; }
      catch (e) { toast(e.message, 'err'); }
    });
    $('#includeSyn').addEventListener('change', async ev => {
      try { await api('/api/admin/analytics-scope', { method: 'PUT', body: { include_synthetic: ev.target.checked } }); toast('Saved'); }
      catch (e) { toast(e.message, 'err'); ev.target.checked = !ev.target.checked; }
    });
  } catch (e) { el.innerHTML = errBox(e); }
}
async function fetchUsers() {
  const el = $('#adUsers'); el.innerHTML = '<p class="muted">Loading…</p>';
  try {
    const list = await api('/api/admin/users');
    el.innerHTML = `<div class="table-wrap"><table><thead><tr><th>User</th><th>Role</th><th>Department</th><th>Last sign-in</th><th>State</th><th></th></tr></thead><tbody>${list.map(u => `<tr data-user="${fmt.esc(u.username)}"><td>${fmt.esc(u.username)}</td><td><select class="uRole" aria-label="Role of ${fmt.esc(u.username)}">${opts(['viewer', 'department_user', 'analyst', 'municipal_admin', 'admin'], label, u.role)}</select></td><td><select class="uDept" aria-label="Department of ${fmt.esc(u.username)}"><option value="">–</option>${opts(deptNames(), x => x, u.department || '')}</select></td><td class="nowrap">${fmt.dt(u.last_login)}</td><td>${u.disabled ? '<span class="badge gray">disabled</span>' : u.locked_until && new Date(u.locked_until) > new Date() ? '<span class="flag">locked</span>' : '<span class="badge ok">active</span>'}${u.must_change_password ? ' <span class="muted small">must change password</span>' : ''}</td><td class="nowrap"><button type="button" class="btn btn-sm uSave">Save</button> <button type="button" class="btn btn-sm uToggle">${u.disabled ? 'Enable' : 'Disable'}</button> <button type="button" class="btn btn-sm uReset">Reset password</button></td></tr>`).join('')}</tbody></table></div>`;
    el.onclick = async e => {
      const tr = e.target.closest('tr[data-user]'); if (!tr) return;
      const name = tr.dataset.user; let body = null;
      if (e.target.closest('.uSave')) body = { role: $('.uRole', tr).value, department: $('.uDept', tr).value };
      else if (e.target.closest('.uToggle')) body = { disabled: e.target.textContent === 'Disable' };
      else if (e.target.closest('.uReset')) { const p = window.prompt(`Temporary password for ${name} (at least 10 characters). They must change it at next sign-in:`, ''); if (!p) return; body = { password: p }; }
      if (!body) return;
      try { await api(`/api/admin/users/${encodeURIComponent(name)}`, { method: 'PUT', body }); toast('User updated'); fetchUsers(); }
      catch (err) { toast(err.message, 'err'); }
    };
  } catch (e) { el.innerHTML = errBox(e); }
}
async function fetchTaxonomy() {
  const el = $('#adTaxonomy');
  try {
    S.tax = await api('/api/taxonomy');
    const t = S.tax;
    const doc = { categories: t.categories, issue_types: t.issue_types, departments: t.departments };
    el.innerHTML = `<div class="table-wrap"><table><thead><tr><th>Department</th><th>Categories</th></tr></thead><tbody>${Object.entries(t.departments).map(([d, c]) => `<tr><td>${fmt.esc(d)}</td><td>${c.map(label).join(', ')}</td></tr>`).join('')}</tbody></table></div>
      <details class="data-table"><summary>Edit (JSON)</summary><p class="small muted">Changing a department mapping applies at once. Changing categories or issue types changes the questions put to the model, so existing analyses become stale and can be re-analysed with the button above. ${t.customised ? '<b>A customised taxonomy is in use.</b>' : 'The shipped taxonomy is in use.'}</p>
      <textarea id="taxDoc" rows="16" style="font-family:ui-monospace,monospace;font-size:.78rem" aria-label="Taxonomy as JSON">${fmt.esc(JSON.stringify(doc, null, 1))}</textarea>
      <div class="row" style="margin-top:.4rem"><button type="button" class="btn btn-sm btn-primary" id="taxSave">Save taxonomy</button><button type="button" class="btn btn-sm" id="taxReset">Return to the shipped taxonomy</button></div></details>`;
    $('#taxSave').addEventListener('click', async () => {
      let body; try { body = JSON.parse($('#taxDoc').value); } catch (e) { toast('Not valid JSON: ' + e.message, 'err'); return; }
      try { await api('/api/admin/taxonomy', { method: 'PUT', body }); toast('Taxonomy saved'); fetchTaxonomy(); S.explorer.rendered = false; S.geo.rendered = false; }
      catch (e) { toast(e.message, 'err'); }
    });
    $('#taxReset').addEventListener('click', async () => {
      try { await api('/api/admin/taxonomy', { method: 'DELETE' }); toast('Back to the shipped taxonomy'); fetchTaxonomy(); S.explorer.rendered = false; }
      catch (e) { toast(e.message, 'err'); }
    });
  } catch (e) { el.innerHTML = errBox(e); }
}
async function fetchAudit() {
  const el = $('#adAudit'); el.innerHTML = '<p class="muted">Loading…</p>';
  try {
    const p = new URLSearchParams({ limit: '200' });
    const a = $('#auActor').value.trim(), ac = $('#auAction').value.trim();
    if (a) p.set('actor', a);
    if (ac) p.set('action', ac);
    const list = await api('/api/admin/audit?' + p.toString());
    el.innerHTML = list.length ? `<div class="table-wrap" style="max-height:420px" tabindex="0" role="region" aria-label="Audit log entries"><table><thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Target</th><th>Detail</th></tr></thead><tbody>${list.map(x => `<tr><td class="nowrap">${fmt.dt(x.ts)}</td><td>${fmt.esc(x.actor || 'system')}</td><td>${fmt.esc(x.action)}</td><td>${fmt.esc(x.target || '')}</td><td class="small" style="overflow-wrap:anywhere">${fmt.esc(fmt.trunc(JSON.stringify(x.detail || {}), 200))}</td></tr>`).join('')}</tbody></table></div>` : empty('No entries match');
  } catch (e) { el.innerHTML = errBox(e); }
}

// ---------- init ----------
async function init() {
  try { const t = localStorage.getItem('cs_theme'); if (t) document.documentElement.setAttribute('data-theme', t); } catch (e) { /* ignore */ }
  try { S.token = localStorage.getItem('cs_token'); } catch (e) { S.token = null; }
  $('#loginForm').addEventListener('submit', login);
  $('#logoutBtn').addEventListener('click', () => logout(''));
  $('#pwBtn').addEventListener('click', () => passwordDialog(false));
  $('#themeBtn').addEventListener('click', toggleTheme);
  $('#days').addEventListener('change', () => {
    S.days = $('#days').value;
    $('#customRange').hidden = S.days !== 'custom';
    if (S.days !== 'custom') { S.explorer.page = 1; reload(); }
  });
  $('#applyRange').addEventListener('click', () => { S.dateFrom = $('#dateFrom').value; S.dateTo = $('#dateTo').value; S.explorer.page = 1; reload(); });
  $('#dataScope').addEventListener('change', () => { S.data = $('#dataScope').value; S.explorer.page = 1; reload(); });
  $$('#nav button').forEach(b => b.addEventListener('click', () => showPage(b.dataset.page)));
  $('#drawerBackdrop').addEventListener('click', closeDrawer);
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') { if (!$('#modalWrap').hidden) { if (modalClosable) closeModal(); } else closeDrawer(); }
    if (e.key === 'Tab') { if (!$('#modalWrap').hidden) trapFocus($('#modal'), e); else if (!$('#drawerWrap').hidden) trapFocus($('#drawer'), e); }
  });
  document.addEventListener('click', e => {
    const c = e.target.closest('.cite, [data-rec]');
    if (c && !e.target.closest('tr[data-id]')) { e.preventDefault(); openRecord(c.dataset.rec); }
  });
  try {
    S.meta = await api('/api/meta');
    const hint = $('#loginHint');
    if (S.meta.demo_users) { hint.hidden = false; hint.innerHTML = 'Demo accounts: <b>admin</b> / admin123 · <b>muni</b> / muni123 · <b>analyst</b> / analyst123 · <b>dept_roads</b> / dept123 · <b>viewer</b> / viewer123'; }
  } catch (e) { /* the login form still works */ }
  if (S.token) { try { await enterApp(); return; } catch (e) { if (S.token) logout(''); return; } }
  showLogin('');
}
document.addEventListener('DOMContentLoaded', init);
})();
