const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const sleep = ms => new Promise(r => setTimeout(r, ms));
const norm = s => (s || '').replace(/[\s　・（）()]/g, '').toLowerCase();
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const api = async (path, body) => {
  const payload = body ? { ...body, top_k: Number($('#topK').value) } : null;
  const r = await fetch(path, payload ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) } : {});
  if (!r.ok) throw new Error(`${path}: ${r.status} ${await r.text()}`);
  return r.json();
};
const toast = (m) => { const t = $('#toast'); t.textContent = m; t.style.display = 'block'; clearTimeout(t._h); t._h = setTimeout(() => t.style.display = 'none', 7000); };
// div/li を操作可能にする（キーボード: Enter / Space、役割の公開）
const activatable = (el, label) => {
  el.tabIndex = 0; el.setAttribute('role', 'button');
  if (label) el.setAttribute('aria-label', label);
  el.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); el.click(); } });
};

const S = { questions: [], corpus: [], graph: null, current: null, sim: null };
const TYPE_COLOR = { Incident: '#ff3d6e', Lot: '#ffd166', Material: '#ff9f43', Component: '#36e2ff', Vehicle: '#3dffa8',
  Organization: '#b48cff', Facility: '#6c8cff', Person: '#ff7ad9', Entity: '#8a97b8' };
const TYPE_JA = { Incident: '事故', Lot: 'ロット', Material: '素材', Component: '部品/ユニット', Vehicle: '車種', Organization: '会社', Facility: '工場', Person: '人物' };

/* ---------------- 星空 ---------------- */
(() => {
  const c = $('#stars'), x = c.getContext('2d'); let W, H, P;
  const init = () => { W = c.width = innerWidth; H = c.height = innerHeight; P = Array.from({ length: 160 }, () => ({ x: Math.random() * W, y: Math.random() * H, z: Math.random() * 1.5 + .2, v: Math.random() * .25 + .05 })); };
  const tick = () => { x.clearRect(0, 0, W, H); for (const p of P) { if (!matchMedia('(prefers-reduced-motion: reduce)').matches) { p.y -= p.v * p.z; if (p.y < 0) p.y = H; } x.fillStyle = `rgba(${getComputedStyle(document.documentElement).getPropertyValue('--star')},${.15 + p.z * .25})`; x.fillRect(p.x, p.y, p.z, p.z); } requestAnimationFrame(tick); };
  addEventListener('resize', init); init(); tick();
})();

/* ---------------- オープニング ---------------- */
async function opening() {
  for (const p of $$('.op-line')) {
    const t = p.dataset.t;
    for (let i = 1; i <= t.length; i++) { p.textContent = t.slice(0, i); if (!matchMedia('(prefers-reduced-motion: reduce)').matches) await sleep(38); }
    await sleep(380);
  }
  $('#startBtn').disabled = false;
}
$('#startBtn').onclick = () => { $('#opening').classList.add('gone'); if (S.questions[0]) runMission(S.questions[0]); };
document.addEventListener('keydown', e => { if (e.key === 'Escape') { $('#opening').classList.add('gone'); $('#startBtn').disabled = false; } });

/* ---------------- テーマ（ライト / ダーク / システム） ---------------- */
const THEME_KEY = 'kg-theme', DARK_MQ = matchMedia('(prefers-color-scheme: dark)');
const applyTheme = (pref) => {
  document.documentElement.dataset.theme = pref === 'system' ? (DARK_MQ.matches ? 'dark' : 'light') : pref;
  $$('.theme button').forEach(b => b.setAttribute('aria-checked', String(b.dataset.theme === pref)));
};
const initTheme = () => {
  let pref = 'system'; try { pref = localStorage.getItem(THEME_KEY) || 'system'; } catch { }
  applyTheme(pref);
  $$('.theme button').forEach(b => b.onclick = () => { pref = b.dataset.theme; try { localStorage.setItem(THEME_KEY, pref); } catch { } applyTheme(pref); });
  DARK_MQ.addEventListener('change', () => { if (pref === 'system') applyTheme('system'); });
};
initTheme();

/* ---------------- タブ ---------------- */
$$('.tab').forEach(b => b.onclick = () => {
  $$('.tab').forEach(x => { x.classList.toggle('active', x === b); x.setAttribute('aria-current', x === b ? 'page' : 'false'); });
  $$('.view').forEach(v => v.classList.toggle('active', v.id === 'view-' + b.dataset.view));
  if (b.dataset.view === 'ingest' && !$('#ingestFrame').src) $('#ingestFrame').src = $('#ingestFrame').dataset.src;
  if (b.dataset.view === 'arch' && A.spec) { fitArch(); if (A.flow && A.last[A.flow.id] && !A.live) selectFlow(A.flow.id); }
});

/* ---------------- 初期化 ---------------- */
async function init() {
  opening();
  [S.questions, S.corpus] = await Promise.all([api('/api/questions'), api('/api/corpus')]);
  renderMissions(); renderDocs(); renderDocGrids();
  api('/api/info').then(i => {
    $('#graphCaption').textContent = `エンティティグラフ（抽出・計画: ${i.iqModel} ／ 回答: ${i.chat}）`;
    $('#info').innerHTML = [['回答', i.chat], ['Decision', i.decision], ['KB', i.knowledgeBase], ['graph', i.graphName], ['文書', i.docs], ['通常検索 k', i.topK]]
      .map(([k, v]) => `<span class="chip">${k} <b>${esc(v)}</b></span>`).join('');
  }).catch(e => toast('info: ' + e.message));
  api('/api/graph').then(g => { S.graph = g; drawGraph(g); }).catch(e => toast('グラフ取得に失敗: ' + e.message));
  api('/api/ontology').then(renderOntology).catch(e => toast('オントロジー取得に失敗: ' + e.message));
  initArch().catch(e => toast('アーキテクチャ定義の取得に失敗: ' + e.message));
}

function renderMissions() {
  $('#topK').onchange = () => { $('#baselineK').textContent = $('#topK').value; };
  $('#missions').innerHTML = S.questions.map(q => `
    <button class="mission" data-id="${q.id}">
      <span class="ty ${q.type}">${esc(q.type_label)}</span>
      <div class="id">${q.id}</div><div class="tt">${esc(q.title)}</div>
      <div class="res"><span class="rs"></span><span class="rg"></span></div>
    </button>`).join('');
  $$('.mission').forEach(b => b.onclick = () => runMission(S.questions.find(q => q.id === b.dataset.id)));
  $('#askBtn').onclick = () => { const t = $('#q').value.trim(); if (t) run({ question: t, qid: null }); };
  $('#q').addEventListener('keydown', e => { if (e.key === 'Enter') $('#askBtn').click(); });
}

function renderDocGrids() {
  for (const side of ['#sideSearch', '#sideGraph']) {
    $(`${side} .docgrid`).innerHTML = S.corpus.map(d => `<div class="doc" data-doc="${d.doc}" title="${esc(d.title)}"><div class="n">${d.doc.slice(0, 3)}</div>${esc(d.title.slice(0, 14))}</div>`).join('');
    $$(`${side} .doc`).forEach(el => { el.onclick = () => openDoc(el.dataset.doc); activatable(el, `原文を開く: ${el.title}`); });
  }
}

function renderDocs() {
  $('#docList').innerHTML = S.corpus.map(d => `<li data-doc="${d.doc}"><button type="button" class="lbtn"><div class="n">${d.doc}</div>${esc(d.title)}</button></li>`).join('');
  $$('#docList li').forEach(li => { li.querySelector('.lbtn').onclick = () => openDoc(li.dataset.doc); });
}
async function openDoc(name) {
  $$('.tab').find(t => t.dataset.view === 'docs').click();
  $$('#docList li').forEach(li => { const on = li.dataset.doc === name; li.classList.toggle('active', on); li.setAttribute('aria-current', on ? 'true' : 'false'); });
  const d = await api('/api/corpus/' + name);
  $('#docBody').textContent = d.text;
}
function renderOntology(o) {
  const g = o['@graph'] || [];
  $('#ontology').innerHTML = g.map(x => {
    const id = (x['@id'] || '').replace('sc:', '');
    const isCls = (x['@type'] || '').includes('Class');
    const dom = x['rdfs:domain']?.['@id']?.replace('sc:', ''), rng = x['rdfs:range']?.['@id']?.replace('sc:', '');
    return `<span class="${isCls ? 'cls' : ''}" title="${esc(x['rdfs:comment'] || '')}">${isCls ? '◆ ' + id : `${dom} —${id}→ ${rng}`}</span>`;
  }).join('');
}

/* ---------------- グラフ描画 ---------------- */
function drawGraph(g) {
  const svg = d3.select('#graph'); svg.selectAll('*').remove();
  const { width: W, height: H } = $('#graph').getBoundingClientRect();
  const nodes = g.nodes.map(n => ({ ...n })), byId = new Map(nodes.map(n => [n.id, n]));
  const links = g.edges.filter(e => byId.has(e.source) && byId.has(e.target)).map(e => ({ ...e }));
  const root = svg.append('g');
  svg.call(d3.zoom().scaleExtent([.3, 4]).on('zoom', e => root.attr('transform', e.transform)));
  const link = root.append('g').selectAll('line').data(links).join('line').attr('class', 'link');
  link.append('title').text(d => `${d.source} —${d.predicate}→ ${d.target}\n出典: ${d.doc || '不明'}`);
  const node = root.append('g').selectAll('g').data(nodes).join('g').attr('class', 'node')
    .call(d3.drag().on('start', (e, d) => { if (!e.active) sim.alphaTarget(.2).restart(); d.fx = d.x; d.fy = d.y; })
      .on('drag', (e, d) => { d.fx = e.x; d.fy = e.y; }).on('end', (e, d) => { if (!e.active) sim.alphaTarget(0); d.fx = d.fy = null; }));
  node.append('circle').attr('r', d => 4 + Math.min(10, Math.sqrt(d.degree) * 1.6)).attr('fill', d => TYPE_COLOR[d.type] || TYPE_COLOR.Entity);
  node.append('text').attr('dx', 9).attr('dy', 3).text(d => d.id);
  node.append('title').text(d => `${d.id}（${TYPE_JA[d.type] || d.type}）\n出典: ${d.docs.join(', ')}`);
  const sim = d3.forceSimulation(nodes)
    .force('link', d3.forceLink(links).id(d => d.id).distance(55).strength(.6))
    .force('charge', d3.forceManyBody().strength(-160))
    .force('center', d3.forceCenter(W / 2, H / 2))
    .force('collide', d3.forceCollide(16))
    .on('tick', () => {
      link.attr('x1', d => d.source.x).attr('y1', d => d.source.y).attr('x2', d => d.target.x).attr('y2', d => d.target.y);
      node.attr('transform', d => `translate(${d.x},${d.y})`);
    });
  S.sim = sim; S.d3 = { svg, root, node, link, nodes, links, byId };
  const types = [...new Set(nodes.map(n => n.type))];
  $('#legend').innerHTML = types.map(t => `<span style="--c:${TYPE_COLOR[t] || '#aaa'}">● ${TYPE_JA[t] || t}</span>`).join('') + `<span>${nodes.length} ノード / ${links.length} 関係</span>`;
}

function matchNodes(terms) {
  if (!S.d3) return [];
  const ts = terms.map(norm).filter(t => t.length >= 2);
  return S.d3.nodes.filter(n => { const k = norm(n.id); return ts.some(t => k === t || (k.length >= 3 && t.includes(k)) || (t.length >= 3 && k.includes(t))); });
}

function highlight(res, q) {
  if (!S.d3) return;
  const a = res.answer || {};
  const path = a.path || [], items = a.answer_items || [];
  const edgeNames = res.hits || [];
  const on = new Set(matchNodes([...path, ...items, ...edgeNames]).map(n => n.id));
  const ans = new Set(matchNodes(items).map(n => n.id));
  const forbid = new Set(matchNodes(q?.forbidden || []).map(n => n.id));
  const { svg, node, link } = S.d3;
  svg.classed('dim', on.size > 0);
  node.classed('on', d => on.has(d.id)).classed('ans', d => ans.has(d.id)).classed('forbid', d => forbid.has(d.id) && !on.has(d.id));
  link.classed('on', d => on.has(d.source.id) && on.has(d.target.id));
  pulsePath(path);
}

async function pulsePath(path) {
  const seq = path.map(p => matchNodes([p])[0]).filter(Boolean);
  const { root } = S.d3;
  root.selectAll('.pulse').remove();
  for (let i = 0; i < seq.length - 1; i++) {
    const a = seq[i], b = seq[i + 1];
    root.append('circle').attr('class', 'pulse').attr('r', 5).attr('cx', a.x).attr('cy', a.y)
      .transition().duration(650).ease(d3.easeCubicInOut).attr('cx', b.x).attr('cy', b.y).remove();
    await sleep(520);
  }
}

function resetGraph() { if (!S.d3) return; S.d3.svg.classed('dim', false); S.d3.node.classed('on ans forbid', false); S.d3.link.classed('on', false); }

/* ---------------- 対決 ---------------- */
function runMission(q) {
  $$('.mission').forEach(b => b.classList.toggle('active', b.dataset.id === q.id));
  $('#q').value = q.question;
  run({ question: q.question, qid: q.id });
}

function sideReset(side, q) {
  const el = $(side);
  el.classList.remove('win', 'lose');
  $('.steps', el).innerHTML = ''; $('.answer', el).innerHTML = ''; $('.verdict', el).innerHTML = '';
  if ($('.gql', el)) { $('.gql', el).classList.remove('show'); $('.gql', el).textContent = ''; }
  $$('.doc', el).forEach(d => { d.className = 'doc'; if (q?.required_docs?.includes(d.dataset.doc)) d.classList.add('req'); });
}
function step(side, text, cls = 'run') {
  const s = document.createElement('div'); s.className = 'step ' + cls; s.innerHTML = `<span class="dot"></span><span>${text}</span>`;
  $(`${side} .steps`).appendChild(s); return s;
}

async function run({ question, qid }) {
  if (S.busy) return;
  setBusy(true, 'arena'); S.job.question = question;
  try {
  const q = S.questions.find(x => x.id === qid);
  S.current = q;
  sideReset('#sideSearch', q); sideReset('#sideGraph', q); resetGraph();
  $('#chain').innerHTML = '';
  $('#pSearch').textContent = $('#pGraph').textContent = '…'; $('#gFill').style.left = '50%';

  const s1 = step('#sideSearch', 'クエリをベクトル化し、キーワード＋ベクトルでチャンクを検索…');
  const g1 = step('#sideGraph', 'クエリ計画：エンティティと関係を特定し GQL を生成…');
  const gTimer = setTimeout(() => { g1.className = 'step done'; step('#sideGraph', 'グラフを多段走査し、各エッジの来歴チャンクをハイドレート…'); }, 3500);

  api('/api/route', { question }).then(showRoute).catch(e => toast(e.message));
  const failure = (side, e) => { step(side, '失敗: ' + esc(e.message), 'err'); return { error: e.message }; };
  const pS = api('/api/ask/search', { question, qid }).then(r => { s1.className = 'step done'; return showResult('#sideSearch', r, q); }).catch(e => failure('#sideSearch', e));
  const pG = api('/api/ask/graph', { question, qid }).then(r => { $$('#sideGraph .step').forEach(x => x.className = 'step done'); return showResult('#sideGraph', r, q); }).catch(e => failure('#sideGraph', e)).finally(() => clearTimeout(gTimer));
  const [rs, rg] = await Promise.allSettled([pS, pG]);
  if (rs.value?.calls) A.last.search = rs.value;
  if (rg.value?.calls) A.last.graph = rg.value;
  if (A.flow && A.flow.id !== 'route') A.live = null;
  const a = rs.value?.score, b = rg.value?.score;
  if (a && b && a.correct !== b.correct) {
    $(a.correct ? '#sideSearch' : '#sideGraph').classList.add('win');
    $(a.correct ? '#sideGraph' : '#sideSearch').classList.add('lose');
  } else if (a && b && a.correct && b.correct) { $('#sideSearch').classList.add('win'); $('#sideGraph').classList.add('win'); }
  const mb = q && $(`.mission[data-id="${q.id}"]`);
  if (mb && a && b) {
    $('.rs', mb).innerHTML = `<span style="color:var(--search)">A ${I(a.correct ? 'check' : 'x')}</span>`;
    $('.rg', mb).innerHTML = `<span style="color:var(--graph)">B ${I(b.correct ? 'check' : 'x')}</span>`;
  }
  } finally { setBusy(false); }
}

// S.job.done は実行中の処理の完了を待つため（アーキテクチャ タブの再生が対決タブの実行に合流する）
function setBusy(busy, kind) {
  S.busy = busy;
  if (busy) { let done; S.job = { kind, done: new Promise(r => done = r) }; S.job.finish = done; }
  else if (S.job) { S.job.finish(); S.job = null; }
  $$('.mission, #askBtn, #evalBtn, #topK').forEach(b => b.disabled = busy);
}

function showRoute(r) {
  if (r?.calls) A.last.route = r;
  const a = r.answers?.strategy || {};
  const p = probs(a);
  const g = p.graph ?? (a.choice === 'graph' ? 1 : 0), s = p.search ?? (a.choice === 'search' ? 1 : 0);
  const tot = (g + s) || 1;
  $('#pGraph').textContent = Math.round(g / tot * 100) + '%';
  $('#pSearch').textContent = Math.round(s / tot * 100) + '%';
  $('#gFill').style.left = (g / tot * 100) + '%';
}
function probs(a) {
  const src = a.probabilities || a.choices || a.distribution || {};
  if (Array.isArray(src)) return Object.fromEntries(src.map(x => [x.choice || x.option || x.name, x.probability ?? x.p]));
  return src;
}
function groundedP(gr) {
  const a = gr?.answers?.supported; if (!a) return null;
  for (const k of ['noul', 'probability', 'p', 'value', 'score']) if (typeof a[k] === 'number') return a[k];
  if (typeof a === 'number') return a;
  const p = probs(a); if (typeof p.true === 'number') return p.true;
  return null;
}

async function showResult(side, r, q) {
  const el = $(side);
  if (r.error) { step(side, '失敗: ' + esc(String(r.error).slice(0, 300)), 'err'); return r; }
  (r.trace || []).forEach(t => { const s = step(side, `${esc(t.step)}${t.detail ? `：<span class="d">${esc(String(t.detail).slice(0, 160))}</span>` : ''}${t.count != null ? `（${t.count}件）` : ''}`, 'done'); });
  step(side, `取得 ${r.timing.retrieve_ms}ms ／ 回答生成 ${r.timing.llm_ms}ms`, 'done');

  // 文書の点灯
  const docs = [...new Set((r.evidence || []).map(e => e.doc).filter(Boolean))];
  for (const d of docs) { const c = $(`.doc[data-doc="${d}"]`, el); if (c) { c.classList.add('hit', 'lit'); await sleep(90); } }
  $$('.doc.req', el).forEach(c => { if (!c.classList.contains('hit')) c.classList.add('miss'); });
  $$('.doc', el).forEach(c => { const st = c.classList.contains('hit') ? '取得済み' : c.classList.contains('miss') ? '必要な文書が未取得' : ''; c.setAttribute('aria-label', `原文を開く: ${c.title}${st ? '（' + st + '）' : ''}`); if (st) c.title = ` ／ ${st}`; });

  if (r.gql?.length && $('.gql', el)) {
    const g = $('.gql', el);
    g.textContent = r.gql.join('\n\n'); g.tabIndex = 0; g.setAttribute('role', 'region'); g.setAttribute('aria-label', 'GQL と返却行');
    if (r.rows?.length) {
      const cols = r.columns?.length ? r.columns : Object.keys(r.rows[0]);
      const cell = v => esc(Array.isArray(v) ? v.join(' → ') : v ?? '—');
      g.insertAdjacentHTML('beforeend', `<div class="gres">GQL の返却行（${r.rows.length} 行）<table><tr>${cols.map(c => `<th>${esc(c)}</th>`).join('')}</tr>${r.rows.slice(0, 12).map(row => `<tr>${cols.map(c => `<td>${cell(row[c])}</td>`).join('')}</tr>`).join('')}</table></div>`);
    }
    g.classList.add('show');
  }

  // 回答（タイプライター）
  const a = r.answer || {}, box = $('.answer', el);
  box.innerHTML = `<div class="items">${(a.answer_items || []).map(x => `<span class="it">${esc(x)}</span>`).join('')}</div><div class="txt typing"></div>
    ${a.path?.length ? `<div class="path">経路: ${a.path.map(x => `<span>${esc(x)}</span>`).join(' → ')}</div>` : ''}
    ${docs.length ? `<div class="evidence">根拠となった原文（確認する）: ${docs.map(d => `<button type="button" data-doc="${esc(d)}">${esc(d)}</button>`).join('')}</div>` : ''}`;
  $$('.evidence button', box).forEach(b => b.onclick = () => openDoc(b.dataset.doc));
  const txt = $('.txt', box), full = a.answer || '';
  for (let i = 0; i <= full.length; i += 3) { txt.textContent = full.slice(0, i); await sleep(8); }
  txt.textContent = full; txt.classList.remove('typing');

  if (side === '#sideGraph') {
    highlight(r, q);
    $('#chain').innerHTML = (a.path || []).map((x, i) => `${i ? `<span class="ar" style="animation-delay:${i * .25 - .1}s">→</span>` : ''}<span class="c" style="animation-delay:${i * .25}s">${esc(x)}</span>`).join('');
  }

  // 判定
  const v = $('.verdict', el), sc = r.score, gp = groundedP(r.grounded);
  let html = '';
  if (sc) {
    html += `<div class="vbig ${sc.correct ? 'ok' : 'ng'}">${sc.correct ? '自動判定: 一致' : '自動判定: 不一致'}</div>`;
    if (sc.missing.length) html += `<div class="vrow">欠落 <b style="color:var(--ng)">${sc.missing.map(esc).join('、')}</b></div>`;
    if (sc.forbidden_hit.length) html += `<div class="vrow">誤検出 <b style="color:var(--ng)">${sc.forbidden_hit.map(esc).join('、')}</b></div>`;
    if (sc.sequence_ok === false) html += `<div class="vrow">経路の順序が一致しません</div>`;
    html += meter('必要な根拠文書の取得率', sc.evidence_coverage, side === '#sideGraph' ? 'var(--graph)' : 'var(--search)');
  }
  if (gp != null) html += meter('根拠性（Decision 判定）', gp, gp > .5 ? 'var(--ok)' : 'var(--ng)');
  if (r.grounded?.error) html += `<div class="vrow">根拠性判定に失敗: ${esc(r.grounded.error)}</div>`;
  html += `<div class="vrow">取得文書 <b>${docs.length}</b> ／ 回答トークン <b>${r.tokens ?? '–'}</b></div>`;
  v.innerHTML = html;
  requestAnimationFrame(() => $$('.meter i', v).forEach(i => i.style.width = i.dataset.w));
  return r;
}
const meter = (label, x, color) => `<div class="vrow">${label} <b>${Math.round(x * 100)}%</b></div><div class="meter"><i data-w="${Math.round(x * 100)}%" style="background:${color}"></i></div>`;

/* ---------------- 全問評価 ---------------- */
$('#evalBtn').onclick = async () => {
  if (S.busy) return;
  setBusy(true, 'eval');
  try {
  const tb = $('#evalTbl tbody');
  tb.innerHTML = S.questions.map(q => `<tr data-id="${q.id}"><td>${q.id}</td><td>${esc(q.type_label)}</td><td>${esc(q.question)}</td><td class="cell cs">…</td><td class="cell cg">…</td></tr>`).join('');
  const tally = { s: [], g: [] };
  const cell = (r) => {
    if (r.error || !r.score) return `<span class="r ng">エラー</span><div class="m">${esc(String(r.error || '').slice(0, 120))}</div>`;
    const sc = r.score, gp = groundedP(r.grounded);
    return `<span class="r ${sc.correct ? 'ok' : 'ng'}">${I(sc.correct ? 'check' : 'x')} ${sc.correct ? '一致' : '不一致'}</span>
      <div class="m">項目再現率 ${Math.round(sc.recall * 100)}% ／ 根拠文書 ${Math.round(sc.evidence_coverage * 100)}%${gp != null ? ` ／ 根拠性 ${Math.round(gp * 100)}%` : ''}</div>
      ${sc.missing.length ? `<div class="m">欠落: ${sc.missing.map(esc).join('、')}</div>` : ''}${sc.forbidden_hit.length ? `<div class="m" style="color:var(--ng)">誤検出: ${sc.forbidden_hit.map(esc).join('、')}</div>` : ''}
      ${sc.sequence_ok === false ? '<div class="m">経路の順序が不一致</div>' : ''}
      <div class="m">${esc((r.answer?.answer || '').slice(0, 90))}…</div>`;
  };
  const upd = () => {
    const f = (arr) => arr.length ? `${arr.filter(x => x.correct).length}/${arr.length}` : '–';
    const cov = (arr) => arr.length ? Math.round(arr.reduce((a, x) => a + x.evidence_coverage, 0) / arr.length * 100) : 0;
    $('#bsS').textContent = f(tally.s); $('#bsG').textContent = f(tally.g);
    $('#bsS2').textContent = `根拠文書の平均取得率 ${cov(tally.s)}%`; $('#bsG2').textContent = `根拠文書の平均取得率 ${cov(tally.g)}%`;
  };
  for (const q of S.questions) {
    const tr = $(`tr[data-id="${q.id}"]`, tb);
    const [rs, rg] = await Promise.all([
      api('/api/ask/search', { question: q.question, qid: q.id }).catch(e => ({ error: e.message })),
      api('/api/ask/graph', { question: q.question, qid: q.id }).catch(e => ({ error: e.message }))]);
    $('.cs', tr).innerHTML = cell(rs); $('.cg', tr).innerHTML = cell(rg);
    tally.s.push(rs.score || { correct: false, evidence_coverage: 0 });
    tally.g.push(rg.score || { correct: false, evidence_coverage: 0 });
    upd();
  }
  } finally { setBusy(false); }
};

init().catch(e => toast(e.message));

/* ---------------- Azure アーキテクチャ ---------------- */
const A = { spec: null, flow: null, i: -1, playing: false, tok: 0, live: null, last: {} };
const RM = matchMedia('(prefers-reduced-motion: reduce)');
const ICON = { client: 'monitor', compute: 'compute', identity: 'key', search: 'search', ai: 'sparkle', data: 'database', ops: 'box' };
const I = n => `<svg class="i" aria-hidden="true"><use href="#i-${n}"/></svg>`;
const CALL_JA = { 'entra:search': 'Entra ID トークン（Search）', 'entra:cognitive': 'Entra ID トークン（Foundry）', 'search:meta': 'Search 構成の取得',
  'search:docs': 'Search ハイブリッド検索', 'search:retrieve': 'Knowledge Base retrieve', 'openai:chat': '回答生成（chat/completions）', 'foundry:decision': 'Microsoft Decision', other: 'その他' };
const NH = 50, comp = id => A.spec.components.find(c => c.id === id), nw = c => c.w || 170;
const fmt = n => n == null ? '–' : Number(n).toLocaleString('ja-JP');
const speed = () => Number($('#archSpeed').value) || 1;

async function initArch() {
  A.spec = await api('/api/architecture');
  drawArch(); renderArchCards();
  $('#flowTabs').innerHTML = A.spec.flows.map(f => `<button role="tab" data-f="${f.id}" style="--fc:${f.color}">${esc(f.label)}</button>`).join('');
  $$('#flowTabs button').forEach(b => b.onclick = () => selectFlow(b.dataset.f));
  $('#archPlay').onclick = () => A.playing ? pauseArch() : playArch();
  $('#archNext').onclick = () => { pauseArch(); if (A.i < A.flow.steps.length - 1) playStep(A.i + 1); };
  $('#archPrev').onclick = () => { pauseArch(); if (A.i > 0) playStep(A.i - 1, true); };
  $('#archLiveBtn').onclick = archLive;
  $('#archQ').addEventListener('keydown', e => { if (e.key === 'Enter') archLive(); });
  selectFlow('graph');
}

function drawArch() {
  const [W, H] = A.spec.viewBox, svg = d3.select('#archSvg').attr('viewBox', `0 0 ${W} ${H}`);
  svg.selectAll('*').remove();
  const zg = svg.append('g').selectAll('g').data(A.spec.zones).join('g').attr('class', 'az-zone');
  zg.append('rect').attr('x', d => d.x).attr('y', d => d.y).attr('width', d => d.w).attr('height', d => d.h).attr('rx', 14);
  zg.append('text').attr('x', d => d.x + 12).attr('y', d => d.y + 20).text(d => d.label).each(function (d) { fit(this, d.w - 24); });
  svg.append('g').selectAll('path').data(A.spec.links).join('path').attr('class', 'az-link')
    .attr('d', ([a, b]) => { const p = comp(a), q = comp(b); return `M${p.x},${p.y}L${q.x},${q.y}`; });
  A.hops = svg.append('g');
  const ng = svg.append('g').selectAll('g').data(A.spec.components).join('g').attr('class', 'az-node').attr('data-id', d => d.id)
    .attr('transform', d => `translate(${d.x - nw(d) / 2},${d.y - NH / 2})`).attr('tabindex', 0).attr('role', 'button')
    .attr('aria-label', d => `${d.label} ${d.sub}`)
    .on('click', (e, d) => showComp(d.id)).on('keydown', (e, d) => { if (e.key === 'Enter') showComp(d.id); });
  ng.append('rect').attr('width', nw).attr('height', NH).attr('rx', 10);
  ng.append('use').attr('class', 'ic').attr('href', d => '#i-' + (ICON[d.kind] || 'box')).attr('x', 9).attr('y', 17).attr('width', 20).attr('height', 20);
  ng.append('text').attr('class', 'l1').attr('x', 34).attr('y', 22).text(d => d.label);
  ng.append('text').attr('class', 'l2').attr('x', 34).attr('y', 39).text(d => d.sub);
  A.over = svg.append('g');
  A.nodes = ng;
}
function fit(el, max) { try { if (el.getComputedTextLength() > max) d3.select(el).attr('textLength', max).attr('lengthAdjust', 'spacingAndGlyphs'); } catch { } }
function fitArch() { if (!A.nodes) return; A.nodes.each(function (d) { $$('text.l1, text.l2', this).forEach(t => fit(t, nw(d) - 42)); }); $$('.az-zone text').forEach((t, i) => fit(t, A.spec.zones[i].w - 24)); }

function renderArchCards() {
  $('#archCards').innerHTML = A.spec.components.map(c => `<div class="card" data-id="${c.id}" tabindex="0">
    <h3>${I(ICON[c.kind] || 'box')} ${esc(c.label)}</h3><div class="t">${esc(c.name)}${c.armType ? ' ／ ' + esc(c.armType) : ''}</div><p>${esc(c.purpose)}</p></div>`).join('');
  $$('#archCards .card').forEach(el => { el.onclick = () => { showComp(el.dataset.id); $('#archSvg').scrollIntoView({ behavior: RM.matches ? 'auto' : 'smooth', block: 'center' }); }; activatable(el); });
}

function showComp(id) {
  const c = comp(id); if (!c) return;
  A.nodes.classed('sel', d => d.id === id);
  $('#archComp').innerHTML = `<h3>${I(ICON[c.kind] || 'box')} ${esc(c.label)}</h3><div class="t">${esc(c.name)}${c.armType ? '<br>' + esc(c.armType) : '<br>（Azure 外部 / 共通基盤）'}</div>
    <p><b>目的</b>：${esc(c.purpose)}</p><b>機能</b><ul>${c.functions.map(x => `<li>${esc(x)}</li>`).join('')}</ul>
    <b>主な設定</b><ul>${c.config.map(x => `<li>${esc(x)}</li>`).join('')}</ul>`;
}

function selectFlow(id, keepLive = false) {
  pauseArch(); A.tok++;
  A.flow = A.spec.flows.find(f => f.id === id); A.i = -1;
  if (!keepLive) A.live = A.last[id] ? bindLive(A.flow, A.last[id]) : null;
  const fc = A.flow.color;
  $('#view-arch').style.setProperty('--fc', fc);
  $$('#flowTabs button').forEach(b => { b.classList.toggle('active', b.dataset.f === id); b.setAttribute('aria-selected', String(b.dataset.f === id)); });
  $('#archSummary').textContent = A.flow.summary + (A.live ? '（直近の実リクエストの実測値を表示中）' : '');
  if (!S.job?.waiting) $('#archLiveBtn').disabled = !A.flow.live;
  $('#archQ').disabled = !A.flow.live;
  $('#archQ').placeholder = A.flow.live ? '質問を入力すると、実際の呼び出しを計測して再生します' : 'このシナリオはデプロイ時の処理のため、定義に基づく再生のみです';
  A.hops.selectAll('*').remove(); A.over.selectAll('*').remove();
  A.nodes.classed('src dst dim', false);
  const used = new Set(A.flow.steps.flatMap(s => [s.from, s.to]));
  A.nodes.classed('dim', d => !used.has(d.id));
  $('#archSteps').innerHTML = A.flow.steps.map((s, i) => `<li data-i="${i}"><button type="button" class="lbtn"><b>${i + 1}</b><span>${esc(comp(s.from).label)} → ${esc(comp(s.to).label)}：${esc(s.packet)}${s.internal ? ' <span class="tag">IQ 内部</span>' : ''}</span><span class="ms">${liveMs(i)}</span></button></li>`).join('');
  $$('#archSteps li').forEach(li => { li.querySelector('.lbtn').onclick = () => { pauseArch(); playStep(Number(li.dataset.i), true); }; });
  $('#archStep').innerHTML = `<div class="no">${A.flow.steps.length} ステップ</div><h3>${esc(A.flow.label)}</h3><p class="muted">再生ボタンで自動再生、「次のステップ」ボタンで1ステップずつ進めます。</p>`;
  renderTrace(A.live?.res);
}

function liveMs(i) { const l = A.live?.steps[i]; return l?.ms != null ? `${fmt(l.ms)}ms` : ''; }

function bindLive(flow, res, clientMs) {
  const calls = res.calls || []; let ptr = 0;
  const steps = flow.steps.map((s, i) => {
    if (s.match) {
      const start = calls.findIndex((c, k) => k >= ptr && c.key === s.match);
      if (start < 0) return { skip: true, note: s.match.startsWith('entra') ? '今回は呼び出しなし' : '今回は呼び出しなし（キャッシュ済み）' };
      const got = [calls[start]]; let last = start;
      for (let k = start + 1; k < calls.length; k++) { if (calls[k].key === s.match) { got.push(calls[k]); last = k; } else if (!calls[k].key.startsWith('entra')) break; }
      ptr = s.match.startsWith('entra') ? start + 1 : last + 1;
      return { calls: got, ms: got.reduce((a, c) => a + (c.ms || 0), 0) };
    }
    if (s.trace) { const t = (res.trace || []).find(x => x.step === s.trace); return t ? { ms: t.ms, note: t.detail } : { skip: true, note: 'activity に記録なし' }; }
    if (i === 0 && clientMs != null) return { ms: clientMs, note: 'ブラウザーで計測した往復時間（全体）' };
    if (i === flow.steps.length - 1) return { note: `応答 ${fmt(JSON.stringify(res).length)} 文字 ／ Azure 呼び出し ${calls.filter(c => !c.cached).length} 回` };
    return null;
  });
  return { steps, res };
}

function liveHtml(i) {
  const l = A.live?.steps[i]; if (!l) return '';
  if (l.skip) return `<div class="live skip">実測：${esc(l.note)}</div>`;
  if (l.calls) return `<div class="live">実測：${l.calls.map(c => c.method === 'TOKEN'
    ? `${c.cached ? 'キャッシュ命中' : '新規取得'} ${fmt(c.ms)}ms`
    : `${esc(c.method)} → ${c.status}　${fmt(c.ms)}ms　送信 ${fmt(c.req_bytes)}B ／ 受信 ${fmt(c.resp_bytes)}B${c.attempt > 1 ? `（${c.attempt} 回目）` : ''}`).join('<br>')}</div>`;
  return `<div class="live">実測：${l.ms != null ? fmt(l.ms) + 'ms　' : ''}${esc(String(l.note || '').slice(0, 160))}</div>`;
}

function hopPath(a, b, i) {
  const dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy) || 1, k = (i % 2 ? -1 : 1) * Math.min(70, len * .18);
  return `M${a.x},${a.y}Q${(a.x + b.x) / 2 - dy / len * k},${(a.y + b.y) / 2 + dx / len * k} ${b.x},${b.y}`;
}

async function playStep(i, jump = false) {
  const f = A.flow, s = f.steps[i], tok = ++A.tok; A.i = i;
  const a = comp(s.from), b = comp(s.to), l = A.live?.steps[i];
  $$('#archSteps li').forEach((li, k) => { li.classList.toggle('cur', k === i); li.classList.toggle('done', k < i); });
  $('#archSteps li.cur')?.scrollIntoView({ block: 'nearest' });
  const next = f.steps[i + 1];
  $('#archStep').innerHTML = `<div class="no">STEP ${i + 1} / ${f.steps.length}${s.internal ? '<span class="tag">Foundry IQ 内部</span>' : ''}</div>
    <h3>${esc(a.label)} → ${esc(b.label)}</h3>
    <dl><dt>入力データ</dt><dd>${esc(s.input)}</dd><dt>送信先</dt><dd>${esc(b.label)}（${esc(b.name)}）</dd>
    <dt>メッセージ</dt><dd><code>${esc(s.message)}</code></dd><dt>処理</dt><dd>${esc(s.process)}</dd>
    <dt>生成データ</dt><dd>${esc(s.output)}</dd><dt>次の送信先</dt><dd>${next ? `${esc(comp(next.to).label)}（${esc(next.packet)}）` : '完了（画面に表示）'}</dd></dl>${liveHtml(i)}`;
  A.nodes.classed('src', d => d.id === s.from).classed('dst', d => d.id === s.to && s.to !== s.from);
  if (jump) { A.hops.selectAll('*').remove(); f.steps.slice(0, i).forEach((p, k) => drawHop(p, k, true)); }
  A.hops.selectAll('.az-hop').classed('old', true);
  A.over.selectAll('*').remove();
  const dur = (l?.ms != null ? 700 + Math.min(2300, 420 * Math.log10(1 + l.ms)) : 1100) / speed();
  if (s.from === s.to) {
    const r = A.over.append('circle').attr('class', 'az-ring').attr('cx', a.x).attr('cy', a.y).attr('r', 30);
    if (!RM.matches) r.transition().duration(dur).ease(d3.easeCubicOut).attr('r', 110).style('opacity', 0);
  } else {
    const path = drawHop(s, i, false);
    if (!RM.matches) {
      const node = path.node(), L = node.getTotalLength();
      path.attr('stroke-dasharray', `${L} ${L}`).attr('stroke-dashoffset', L).transition().duration(dur).ease(d3.easeCubicInOut).attr('stroke-dashoffset', 0)
        .on('end', function () { d3.select(this).attr('stroke-dasharray', s.internal ? '7 6' : null); });
      const pk = A.over.append('g').attr('class', 'az-packet');
      const w = Math.max(60, s.packet.length * 12 + 16);
      pk.append('rect').attr('x', -w / 2).attr('y', -32).attr('width', w).attr('height', 20).attr('rx', 10);
      pk.append('text').attr('text-anchor', 'middle').attr('y', -18).text(s.packet);
      pk.append('circle').attr('r', 7);
      // 到着直前にラベルを消し、宛先ノード名と重ならないようにする
      const lab = pk.selectAll('rect,text');
      pk.attr('transform', `translate(${a.x},${a.y})`).transition().duration(dur).ease(d3.easeCubicInOut)
        .attrTween('transform', () => t => {
          const p = node.getPointAtLength(t * L);
          lab.style('opacity', t < .1 ? t / .1 : t > .82 ? Math.max(0, (1 - t) / .18) : 1);
          return `translate(${p.x},${p.y})`;
        })
        .on('end', function () { d3.select(this).transition().duration(400).style('opacity', 0).remove(); });
    }
  }
  if (l && (l.ms != null || l.calls)) {
    const txt = l.calls ? l.calls.filter(c => c.method !== 'TOKEN').map(c => `${c.status} · ${fmt(c.ms)}ms`).join(' / ') || (l.calls[0].cached ? 'cache' : `${fmt(l.ms)}ms`) : `${fmt(l.ms)}ms`;
    const bg = A.over.append('g').attr('class', 'az-badge').attr('transform', `translate(${b.x + nw(b) / 2 - 8},${b.y - NH / 2 - 10})`).style('opacity', 0);
    bg.append('rect').attr('x', -txt.length * 6.6 - 10).attr('y', -10).attr('width', txt.length * 6.6 + 14).attr('height', 18).attr('rx', 9);
    bg.append('text').attr('text-anchor', 'end').attr('x', -1).attr('y', 3).text(txt);
    bg.transition().delay(RM.matches ? 0 : dur * .8).duration(300).style('opacity', 1);
  }
  await sleep(RM.matches ? 300 : dur);
  return tok === A.tok;
}
function drawHop(s, i, old) {
  if (s.from === s.to) return null;
  return A.hops.append('path').attr('class', `az-hop${s.internal ? ' internal' : ''}${old ? ' old' : ''}`).attr('d', hopPath(comp(s.from), comp(s.to), i));
}

async function playArch() {
  if (!A.flow) return;
  if (A.i >= A.flow.steps.length - 1) selectFlow(A.flow.id, true);
  A.playing = true; $('#archPlay').innerHTML = I('pause');
  while (A.playing && A.i < A.flow.steps.length - 1) {
    if (!await playStep(A.i + 1)) return;
    await sleep(500 / speed());
  }
  pauseArch();
}
function pauseArch() { A.playing = false; $('#archPlay').innerHTML = I('play'); }

async function archLive() {
  const f = A.flow;
  if (!f?.live) return;
  if (S.busy) return waitAndReplay(f);
  const question = $('#archQ').value.trim() || $('#q').value.trim() || S.questions[0]?.question;
  if (!question) { $('#archTrace').textContent = '再生する質問を入力してください。'; return; }
  $('#archQ').value = question;
  setBusy(true, 'arch'); $('#archLiveBtn').disabled = true; $('#archLiveBtn').textContent = '計測中…';
  $('#archTrace').innerHTML = '<span class="muted">Azure を呼び出しています（グラフ方式は 20〜40 秒程度）…</span>';
  try {
    const t0 = performance.now();
    const qid = S.questions.find(q => q.question === question)?.id || null;
    const res = await api(f.live, { question, qid });
    const ms = Math.round(performance.now() - t0);
    A.last[f.id] = res;
    A.live = bindLive(f, res, ms);
    selectFlow(f.id, true);
    playArch();
  } catch (e) { toast(e.message); $('#archTrace').textContent = '失敗: ' + e.message; }
  finally { setBusy(false); $('#archLiveBtn').textContent = '実リクエストで再生'; $('#archLiveBtn').disabled = !A.flow.live; }
}

// 対決タブ（または開始ボタン）の質問が実行中なら、その完了を待ってから同じ実リクエストを再生する
async function waitAndReplay(f) {
  const job = S.job, btn = $('#archLiveBtn');
  if (!job || job.waiting || job.kind === 'arch') return;
  if (job.kind === 'eval') {
    const m = '全問評価を実行中のため、今は再生できません。評価が終わってからもう一度押してください。';
    $('#archTrace').textContent = m; toast(m); return;
  }
  job.waiting = true;
  const before = A.last[f.id];
  btn.disabled = true; btn.textContent = '完了待ち…';
  $('#archQ').value = job.question || '';
  $('#archTrace').innerHTML = `<span class="muted">対決タブで実行中の質問「${esc(job.question)}」の完了を待っています。終わり次第、その実リクエストの Azure 呼び出しをこの図で再生します…</span>`;
  await job.done;
  btn.textContent = '実リクエストで再生'; btn.disabled = !A.flow?.live;
  if (A.flow !== f) return;
  if (A.last[f.id] && A.last[f.id] !== before) { A.live = bindLive(f, A.last[f.id]); selectFlow(f.id, true); playArch(); }
  else archLive();
}

function renderTrace(res) {
  const calls = res?.calls;
  if (!calls?.length) { if (res) $('#archTrace').textContent = 'このシナリオでは記録された呼び出しがありません。'; return; }
  const max = Math.max(...calls.map(c => c.ms || 0), 1), real = calls.filter(c => !c.cached);
  $('#archTrace').innerHTML = `<div style="margin-bottom:6px">Azure 呼び出し <b>${real.filter(c => c.method !== 'TOKEN').length}</b> 回 ／ トークン新規取得 <b>${real.filter(c => c.method === 'TOKEN').length}</b> 回 ／ 合計 <b>${fmt(real.reduce((a, c) => a + (c.ms || 0), 0))}</b>ms</div>
    <table><tr><th>#</th><th>呼び出し先</th><th>状態</th><th>ms</th><th>送/受 B</th></tr>${calls.map(c => `<tr title="${esc(c.path)}"><td>${c.seq}</td>
    <td>${esc(CALL_JA[c.key] || c.key)}<div class="p muted" style="word-break:break-all">${esc(c.method)} ${esc(c.path)}</div></td>
    <td>${c.cached ? 'cache' : c.status}</td><td>${fmt(c.ms)}<div class="bar" style="width:${Math.round((c.ms || 0) / max * 100)}%"></div></td>
    <td>${c.method === 'TOKEN' ? '–' : `${fmt(c.req_bytes)} / ${fmt(c.resp_bytes)}`}</td></tr>`).join('')}</table>`;
}
