/* ============ 单边策略 ============ */
let outCurrent = 'SS';
const outInstances = [];

function switchOutright(p) {
  outCurrent = p;
  document.querySelectorAll('#out-tabs button').forEach(b => b.classList.toggle('on', b.dataset.p === p));
  renderOutright(p);
}

function renderOutright(key) {
  outInstances.forEach(c => { try { c.dispose(); } catch (e) {} });
  outInstances.length = 0;
  delete charts['out-gauge']; delete charts['out-price']; delete charts['out-equity'];

  const o = DATA.outright[key];
  const s = o.signal, st = o.stats;
  const name = key === 'SS' ? '不锈钢 SS' : '沪镍 NI';
  const tone = s.code === 'long' ? 'bull' : (s.code === 'short' ? 'bear' : 'flat');
  const verdict = s.code === 'flat' ? '观望' : s.direction;

  const bars = s.components.map(c => {
    const sc = Math.max(-100, Math.min(100, c.score));
    const style = sc >= 0 ? `left:50%;width:${(sc / 2).toFixed(1)}%` : `right:50%;width:${(-sc / 2).toFixed(1)}%`;
    const klass = sc >= 20 ? 'good' : (sc <= -20 ? 'bad' : '');
    return `<div class="bar-item">
      <span>${c.name} <small style="color:#9aa09a">${c.weight}%</small></span>
      <div class="bar-track"><i class="${sc >= 0 ? 'pos' : 'neg'}" style="${style}"></i></div>
      <b class="${klass}">${signed(sc, 1)}</b>
    </div>`;
  }).join('');

  const drivers = s.drivers.map(d => `<li>${d}</li>`).join('');
  const modelText = key === 'SS'
    ? '评分 = 0.30×趋势 + 0.15×期限结构 + 0.30×基差 + 0.25×基本面。基本面 = 库存(40%) + 成本利润(30%) + 供给(30%)；基差为 304/2B 无锡现货与主力连续价差。库存使用 300 系周度数据，超过 28 天未更新自动置零。'
    : '评分 = 0.30×趋势 + 0.15×期限结构 + 0.30×镍铁折价估值 + 0.25×基本面。估值看沪镍相对高镍铁纯镍折算价的升水；基本面 = 镍铁库存(40%) + 成本利润(30%) + 供应(30%)。库存超过 45 天未更新自动置零。';

  const html = `
  <div class="out-grid">
    <div class="card signal-card">
      <div class="sig-head">
        <div><div class="sig-name">${name} · 单边择时</div><div class="hint">信号截至 ${DATA.meta.futures_date} 收盘</div></div>
        <span class="tag ${tone}">${verdict}</span>
      </div>
      <div class="sig-score-row">
        <div class="gauge-box" id="out-gauge"></div>
        <div class="sig-verdict">
          <div class="big">${s.code === 'flat' ? '观望' : s.direction}</div>
          <div class="sub">${s.code === 'flat' ? (s.score > 0 ? '偏多倾斜 · 未达阈值' : (s.score < 0 ? '偏空倾斜 · 未达阈值' : '多空均衡')) : '信号已触发 · 按规则执行'}</div>
          <div class="sub">综合分 <b class="num">${signed(s.score, 1)}</b> / 触发阈值 ±25</div>
          <div class="sub">当前仓位 <b>${o.position.slice(-1)[0] === 1 ? '多头 1 手' : (o.position.slice(-1)[0] === -1 ? '空头 1 手' : '空仓')}</b> · 样本 ${fmt(st.days)} 日</div>
        </div>
      </div>
      <div class="bar-list">${bars}</div>
      <ul class="drivers">${drivers}</ul>
    </div>
    <div style="display:flex;flex-direction:column;gap:16px;min-width:0">
      <div class="card chart-card">
        <div class="chart-title">主力连续价格与均线 <span>元/吨 · 收盘价 / MA20 / MA60</span></div>
        <div id="out-price" class="chart" style="height:285px"></div>
      </div>
      <div class="card chart-card">
        <div class="chart-title">策略净值 vs 买入持有 <span>单倍名义 · 2020-07 至 ${DATA.meta.futures_date}</span></div>
        <div id="out-equity" class="chart" style="height:215px"></div>
      </div>
    </div>
  </div>
  <div class="stats-strip">
    <div class="stat"><div class="k">年化收益</div><div class="v ${clsNum(st.ann_ret)}">${pct(st.ann_ret, 2)}</div><div class="s">单倍名义</div></div>
    <div class="stat"><div class="k">基准年化</div><div class="v ${clsNum(st.bench_ann_ret)}">${pct(st.bench_ann_ret, 2)}</div><div class="s">买入持有</div></div>
    <div class="stat"><div class="k">超额年化</div><div class="v ${clsNum(st.excess_ann)}">${pct(st.excess_ann, 2)}</div><div class="s">相对基准</div></div>
    <div class="stat"><div class="k">夏普比率</div><div class="v ${clsNum(st.sharpe)}">${fmt(st.sharpe, 2)}</div><div class="s">年化波动 ${fmt(st.ann_vol, 1)}%</div></div>
    <div class="stat"><div class="k">最大回撤</div><div class="v bad">${pct(st.max_dd, 2)}</div><div class="s">基准 ${pct(st.bench_max_dd, 1)}</div></div>
    <div class="stat"><div class="k">日胜率</div><div class="v">${fmt(st.win_rate, 1)}%</div><div class="s">持仓暴露 ${fmt(st.exposure, 1)}%</div></div>
    <div class="stat"><div class="k">调仓次数</div><div class="v">${st.trades}</div><div class="s">成本 3bp/边</div></div>
  </div>
  <div class="model-note">${modelText}</div>`;

  document.getElementById('out-content').innerHTML = html;

  /* 仪表盘 */
  const gauge = mk('out-gauge');
  outInstances.push(gauge);
  gauge.setOption({
    series: [{
      type: 'gauge', startAngle: 205, endAngle: -25, min: -100, max: 100,
      center: ['50%', '72%'], radius: '112%',
      axisLine: { lineStyle: { width: 10, color: [[0.375, '#7fb69d'], [0.625, '#d8d0c0'], [1, '#c98d85']] } },
      pointer: { icon: 'path://M2 0 L-2 0 L0 -46 Z', length: '74%', width: 5, offsetCenter: [0, 0], itemStyle: { color: C.ink } },
      anchor: { show: true, size: 7, itemStyle: { color: C.ink } },
      axisTick: { show: false }, splitLine: { show: false }, axisLabel: { show: false },
      detail: { valueAnimation: true, offsetCenter: [0, '28%'], fontSize: 22, fontWeight: 650, color: C.ink,
                formatter: v => (v > 0 ? '+' : '') + Number(v).toFixed(1) },
      title: { show: false },
      data: [{ value: s.score }]
    }]
  });

  /* 价格图 */
  const priceChart = mk('out-price');
  outInstances.push(priceChart);
  priceChart.setOption({
    color: [C.ink, C.copper, C.teal],
    tooltip: tipBase({
      formatter: p => `${p[0].axisValue}<br>` + p.map(x => `${x.marker}${x.seriesName} <b>${fmt(x.value)}</b>`).join('<br>')
    }),
    legend: legendBase(),
    grid: { left: 12, right: 16, top: 30, bottom: 38, containLabel: true },
    xAxis: dateAxis(o.dates),
    yAxis: valAxis({ axisLabel: { color: C.muted, fontSize: 10.5, formatter: v => (v / 1000).toFixed(1) + 'k' } }),
    dataZoom: [{ type: 'inside', start: 55, end: 100 }, { type: 'slider', height: 14, bottom: 6, borderColor: 'transparent', backgroundColor: 'rgba(29,37,35,.05)', fillerColor: 'rgba(180,98,50,.16)', handleStyle: { color: C.copper }, textStyle: { color: C.muted, fontSize: 10 } }],
    series: [
      { name: '收盘', type: 'line', data: o.close, showSymbol: false, lineStyle: { width: 1.7 }, emphasis: { focus: 'series' } },
      { name: 'MA20', type: 'line', data: o.ma20, showSymbol: false, lineStyle: { width: 1.1 }, emphasis: { focus: 'series' } },
      { name: 'MA60', type: 'line', data: o.ma60, showSymbol: false, lineStyle: { width: 1.1 }, emphasis: { focus: 'series' } }
    ]
  });

  /* 净值图 */
  const eqChart = mk('out-equity');
  outInstances.push(eqChart);
  eqChart.setOption({
    color: [C.teal, '#b9b3a4'],
    tooltip: tipBase({ formatter: p => `${p[0].axisValue}<br>` + p.map(x => `${x.marker}${x.seriesName} <b>${fmt(x.value, 2)}</b>`).join('<br>') }),
    legend: legendBase(),
    grid: { left: 12, right: 16, top: 28, bottom: 14, containLabel: true },
    xAxis: dateAxis(o.dates),
    yAxis: valAxis({ axisLabel: { color: C.muted, fontSize: 10.5, formatter: v => v.toFixed(1) } }),
    series: [
      { name: '策略净值', type: 'line', data: o.equity, showSymbol: false, lineStyle: { width: 2 },
        areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: 'rgba(31,107,102,.20)' }, { offset: 1, color: 'rgba(31,107,102,0)' }] } } },
      { name: '买入持有', type: 'line', data: o.benchmark, showSymbol: false, lineStyle: { width: 1.3, type: 'dashed' } }
    ]
  });
}

function initOutright() {
  document.querySelectorAll('#out-tabs button').forEach(b => {
    b.addEventListener('click', () => switchOutright(b.dataset.p));
  });
  renderOutright('SS');
}
