/* ============ 核心工具与总览 ============ */
const DATA = JSON.parse(document.getElementById('data').textContent);
const C = {
  up: '#b4463d', down: '#2f7d5c', copper: '#b46232', copper2: '#d88a55',
  teal: '#1f6b66', teal2: '#2c8c85', gold: '#b68a2e', ink: '#1d2523',
  muted: '#7b847d', grid: 'rgba(29,37,35,.07)', card: '#fffdf8', bg2: '#ece5d8'
};
const charts = {};

function mk(id) {
  const el = document.getElementById(id);
  if (!el) return null;
  if (!charts[id]) charts[id] = echarts.init(el);
  return charts[id];
}
function disposeCharts() {
  // 保留常驻图表，仅清理需要重绘的同 id 图表
}
window.addEventListener('resize', () => Object.values(charts).forEach(c => { try { c.resize(); } catch (e) {} }));

function fmt(n, d = 0) {
  if (n === null || n === undefined || Number.isNaN(Number(n))) return '—';
  return Number(n).toLocaleString('zh-CN', { minimumFractionDigits: d, maximumFractionDigits: d });
}
function signed(n, d = 0, suffix = '') {
  if (n === null || n === undefined || Number.isNaN(Number(n))) return '—';
  const v = Number(n);
  return (v > 0 ? '+' : '') + fmt(v, d) + suffix;
}
function pct(n, d = 1) {
  if (n === null || n === undefined || Number.isNaN(Number(n))) return '—';
  return signed(n, d, '%');
}
function clsNum(n) { return n > 0 ? 'good' : (n < 0 ? 'bad' : ''); }
function el(html) { const t = document.createElement('template'); t.innerHTML = html.trim(); return t.content.firstElementChild; }
function setText(id, v) { const e = document.getElementById(id); if (e) e.textContent = v; }

const AX = {
  axisLine: { show: true, lineStyle: { color: 'rgba(29,37,35,.14)' } },
  axisTick: { show: false },
  axisLabel: { color: C.muted, fontSize: 11 },
  splitLine: { lineStyle: { color: C.grid } },
  axisPointer: { label: { backgroundColor: '#26302d' } }
};
function tipBase(extra) {
  return Object.assign({
    trigger: 'axis',
    backgroundColor: 'rgba(255,253,248,.97)',
    borderColor: 'rgba(29,37,35,.12)',
    borderWidth: 1,
    padding: [8, 11],
    textStyle: { color: C.ink, fontSize: 12 },
    axisPointer: { type: 'line', lineStyle: { color: 'rgba(29,37,35,.25)', type: 'dashed' } },
    extraCssText: 'border-radius:10px;box-shadow:0 8px 24px rgba(37,32,22,.12);'
  }, extra || {});
}
function legendBase() {
  return { top: 0, right: 4, itemWidth: 14, itemHeight: 3, icon: 'roundRect', textStyle: { color: '#5f6963', fontSize: 11 }, itemGap: 14 };
}
function dateAxis(dates) {
  return Object.assign({}, AX, { type: 'category', data: dates, boundaryGap: false, axisLabel: { color: C.muted, fontSize: 10.5, hideOverlap: true } });
}
function valAxis(opts) {
  return Object.assign({}, AX, { type: 'value', scale: true }, opts || {});
}
function sparkline(vals, color) {
  const arr = (vals || []).filter(v => v !== null && v !== undefined);
  if (arr.length < 2) return '';
  const w = 130, h = 28, min = Math.min(...arr), max = Math.max(...arr), span = max - min || 1;
  const pts = arr.map((v, i) => [i / (arr.length - 1) * w, h - 2 - (v - min) / span * (h - 4)]);
  const path = pts.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' ');
  const area = path + ` L ${w} ${h} L 0 ${h} Z`;
  const cid = 'g' + Math.random().toString(36).slice(2, 8);
  return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">
    <defs><linearGradient id="${cid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${color}" stop-opacity=".32"/><stop offset="1" stop-color="${color}" stop-opacity="0"/></linearGradient></defs>
    <path d="${area}" fill="url(#${cid})"/><path d="${path}" fill="none" stroke="${color}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
}

/* ---------- 顶部信息与行情卡片 ---------- */
function renderTop() {
  const m = DATA.meta, rtSS = DATA.market.SS.realtime, rtNI = DATA.market.NI.realtime;
  setText('top-time', rtSS.ticktime.slice(5));
  setText('top-date', m.futures_date);
  setText('meta-spot', m.spot_date);
  setText('meta-r2', fmt(m.cost_model.r2 * 100, 1) + '%');
  setText('meta-sample', '2020–2026');
  setText('gen-time', new Date().toLocaleString('zh-CN', { hour12: false }));

  const ssClose = DATA.outright.SS.close, niClose = DATA.outright.NI.close;
  const spotSeries = DATA.fundamentals.daily.ss_spot_304;
  const npiEq = DATA.fundamentals.daily.npi_equiv;
  const spotLast = DATA.fundamentals.daily.ss_spot_304.filter(v => v !== null).slice(-1)[0];
  const npiLast = npiEq.filter(v => v !== null).slice(-1)[0];
  const ssMet = DATA.outright.SS.metrics, niMet = DATA.outright.NI.metrics;
  const cards = [
    { name: '不锈钢 SS · 主力 ' + rtSS.main_contract, tag: rtSS.ticktime.slice(11, 16), price: fmt(rtSS.price), chg: rtSS.change, chgPct: rtSS.change_pct,
      foot: `基差 ${signed(ssMet.basis_or_premium)} · 年化升水 ${fmt(ssMet.carry_annual, 1)}%`, spark: sparkline(ssClose.slice(-55), '#f0c58f') },
    { name: '沪镍 NI · 主力 ' + rtNI.main_contract, tag: rtNI.ticktime.slice(11, 16), price: fmt(rtNI.price), chg: rtNI.change, chgPct: rtNI.change_pct,
      foot: `NPI升水 ${pct(niMet.basis_or_premium_pct)} · 年化升水 ${fmt(niMet.carry_annual, 2)}%`, spark: sparkline(niClose.slice(-55), '#8fd4c9') },
    { name: '304/2B 无锡现货', tag: m.spot_date.slice(5), price: fmt(spotLast), chg: null, chgPct: null,
      foot: `对SS主力升水 ${pct(ssMet.basis_or_premium_pct)} · 截至 ${m.spot_date}`, spark: sparkline(spotSeries.slice(-55), '#e7b27b') },
    { name: '高镍铁纯镍折算价', tag: m.spot_date.slice(5), price: fmt(npiLast), chg: null, chgPct: null,
      foot: `NPI ${fmt(DATA.market.SS.fundamentals.npi_high.value)} 元/镍点 · 北方成本 ${fmt(DATA.market.SS.fundamentals.npi_high.value - DATA.market.NI.fundamentals.npi_north_margin.value)} 元/镍点`, spark: sparkline(npiEq.slice(-55), '#a9c7e8') }
  ];
  const box = document.getElementById('ticker-grid');
  box.innerHTML = cards.map(c => {
    const up = c.chg !== null && c.chg >= 0;
    const chgHtml = c.chg === null ? `<span class="tick-foot">日频数据</span>` :
      `<span class="t-chg ${up ? 'up' : 'down'} num">${up ? '▲' : '▼'} ${signed(c.chg)} / ${pct(c.chgPct, 2)}</span>`;
    return `<div class="tick">
      <div class="t-name"><span>${c.name}</span><span class="num">${c.tag}</span></div>
      <div class="t-price num">${c.price}</div>
      ${chgHtml}
      <div class="tick-foot">${c.foot}</div>
      ${c.spark}
    </div>`;
  }).join('');
}

/* ---------- 机会雷达 ---------- */
function renderRadar() {
  const ss = DATA.outright.SS, ni = DATA.outright.NI;
  const mns = ['SS', 'NI'].map(k => ({ ...DATA.calendar[k].main_next, product: k }));
  const activeMn = mns.filter(p => p.signal_code !== 'flat').sort((a, b) => Math.abs(b.z) - Math.abs(a.z))[0];
  const bestPair = activeMn || mns.slice().sort((a, b) => Math.abs(b.z) - Math.abs(a.z))[0];
  const ratio = DATA.cross.ratio.current, cost = DATA.cross.cost_anchor.current;

  function outrightCard(key, o) {
    const s = o.signal, best = s.components.slice().sort((a, b) => Math.abs(b.score) - Math.abs(a.score))[0];
    const tone = s.code === 'long' ? 'bull' : (s.code === 'short' ? 'bear' : 'flat');
    const verdict = s.code === 'flat' ? (s.score > 0 ? '观望 · 偏多倾斜' : (s.score < 0 ? '观望 · 偏空倾斜' : '观望')) : s.direction;
    return `<div class="radar-card ${tone}" data-go="#outright" data-tab="${key}">
      <div class="r-top"><span class="r-kind">单边 · ${key}</span><span class="tag ${tone}">${verdict}</span></div>
      <div class="r-title">${key === 'SS' ? '不锈钢 SS' : '沪镍 NI'}</div>
      <div class="r-signal">最强驱动：${best.name}（${signed(best.score, 1)}）<br>${s.drivers[0]}</div>
      <div class="r-score"><b class="num">${signed(s.score, 1)}</b><span>综合分 / ±25 触发</span></div>
    </div>`;
  }
  let calCard;
  if (bestPair) {
    const active = bestPair.signal_code !== 'flat';
    calCard = `<div class="radar-card ${active ? 'active' : 'flat'}" data-go="#calendar" data-tab="${bestPair.product}">
      <div class="r-top"><span class="r-kind">跨月 · ${bestPair.product}</span><span class="tag ${bestPair.signal_code === 'long' || bestPair.signal_code === 'arb' ? 'bull' : (bestPair.signal_code === 'short' ? 'bear' : 'flat')}">${bestPair.signal}</span></div>
      <div class="r-title">${bestPair.near} / ${bestPair.far}</div>
      <div class="r-signal">主力—次主力价差 ${signed(bestPair.spread, 0)} 元/吨 · z ${fmt(bestPair.z, 2)}<br>年化升水 ${fmt(bestPair.carry_annual, 2)}% vs 持有成本 ${fmt(bestPair.full_carry, 1)}% · 距无风险窗口 ${fmt(bestPair.arb_gap_points)} 元/吨</div>
      <div class="r-score"><b class="num">z ${fmt(bestPair.z, 2)}</b><span>近远月基本面 ${signed(bestPair.fundamental_score, 1)} · ${bestPair.resonance}</span></div>
    </div>`;
  } else calCard = '';
  const ratioActive = ratio.signal_code !== 'flat';
  const crossCard = `<div class="radar-card ${ratioActive ? 'active' : 'flat'}" data-go="#cross">
      <div class="r-top"><span class="r-kind">跨品种 · SS-NI</span><span class="tag ${ratioActive ? 'copper' : 'flat'}">${ratio.signal_code === 'flat' ? '观望' : '触发'}</span></div>
      <div class="r-title">SS-NI 成本价差套利</div>
      <div class="r-signal">${ratio.signal}<br>成本价差 ${fmt(ratio.spread, 1)} 元/镍点（价差率 ${pct(ratio.spread_rate_pct, 2)}）· 合理价溢价 ${pct(cost.premium_pct, 2)}</div>
      <div class="r-score"><b class="num">z ${fmt(ratio.z, 2)}</b><span>${ratio.hedge_lots.split('（')[0]} · 8% 镍含量对冲</span></div>
    </div>`;

  const radar = document.getElementById('radar');
  radar.innerHTML = outrightCard('SS', ss) + outrightCard('NI', ni) + calCard + crossCard;
  radar.querySelectorAll('.radar-card').forEach(card => {
    card.addEventListener('click', () => {
      const go = card.dataset.go;
      if (card.dataset.tab) {
        if (go === '#outright') switchOutright(card.dataset.tab);
        if (go === '#calendar') switchCalendar(card.dataset.tab);
      }
      document.querySelector(go)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
  });
}

/* ---------- 导航高亮 & 入场动画 ---------- */
function initNav() {
  const links = [...document.querySelectorAll('.nav a')];
  const secs = links.map(a => document.querySelector(a.getAttribute('href'))).filter(Boolean);
  const obs = new IntersectionObserver(entries => {
    entries.forEach(e => {
      if (e.isIntersecting) {
        links.forEach(a => a.classList.toggle('active', a.getAttribute('href') === '#' + e.target.id));
      }
    });
  }, { rootMargin: '-25% 0px -65% 0px' });
  secs.forEach(s => obs.observe(s));

  const rev = new IntersectionObserver(entries => {
    entries.forEach(e => { if (e.isIntersecting) { e.target.classList.add('in'); rev.unobserve(e.target); } });
  }, { threshold: 0.04 });
  document.querySelectorAll('.card, .radar-card, .snap, .risk').forEach(n => { n.classList.add('reveal'); rev.observe(n); });
}
