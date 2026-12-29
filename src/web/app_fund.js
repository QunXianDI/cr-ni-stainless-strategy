/* ============ 基本面 & 组合回测 ============ */
function lineOpt(dates, series, opts = {}) {
  return {
    color: series.map(s => s.color),
    tooltip: multiTip(series.reduce((m, s) => { m[s.name] = s.unit || ''; return m; }, {}), series.reduce((m, s) => { m[s.name] = s.digits === undefined ? 0 : s.digits; return m; }, {})),
    legend: legendBase(),
    grid: { left: 12, right: opts.right || 16, top: 30, bottom: 14, containLabel: true },
    xAxis: dateAxis(dates),
    yAxis: valAxis({ axisLabel: { color: C.muted, fontSize: 10.5, formatter: v => opts.yfmt ? opts.yfmt(v) : fmt(v) } }),
    series: series.map(s => ({
      name: s.name, type: 'line', data: s.data, showSymbol: false, connectNulls: true,
      lineStyle: { width: s.width || 1.6, type: s.dashed ? 'dashed' : 'solid' },
      areaStyle: s.area ? { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: s.area }, { offset: 1, color: 'rgba(255,255,255,0)' }] } } : undefined,
      yAxisIndex: s.axis || 0
    }))
  };
}

function renderFundamentals() {
  const f = DATA.fundamentals, snap = f.snapshot;
  const d = f.daily, w = f.weekly, m = f.monthly;
  const ssMet = DATA.outright.SS.metrics, niMet = DATA.outright.NI.metrics;

  const chromeSeries = w.chrome_port_inv.filter(v => v !== null);
  const chrome2026 = w.dates.map((dt, i) => [dt, w.chrome_port_inv[i]]).filter(x => x[0].startsWith('2026') && x[1] !== null);
  const chromeChg = chrome2026.length > 1 ? chrome2026[chrome2026.length - 1][1] - chrome2026[0][1] : null;

  const invDates = m.dates;
  const invTotal = m.npi_inv_total;
  const lastIdx = invTotal.map(v => v !== null).lastIndexOf(true);
  const prevIdx = lastIdx - 12;
  const invYoy = (lastIdx > 12 && invTotal[prevIdx]) ? (invTotal[lastIdx] / invTotal[prevIdx] - 1) * 100 : null;

  const cards = [
    { k: '304/2B 无锡现货', v: fmt(snap.daily.ss_spot_304.value), u: '元/吨', date: snap.daily.ss_spot_304.date, s: `对 SS 主力升水 ${pct(ssMet.basis_or_premium_pct)}` },
    { k: '高镍铁到厂价', v: fmt(snap.daily.npi_high.value), u: '元/镍点', date: snap.daily.npi_high.date, s: `纯镍折算 ${fmt(snap.daily.npi_high.value * 100)} · 北方成本 ${fmt(snap.daily.npi_north_cost.value)}` },
    { k: '高碳铬铁（内蒙）', v: fmt(snap.daily.fecr_price_north.value), u: '元/吨', date: snap.daily.fecr_price_north.date, s: `北方利润 ${signed(snap.daily.fecr_north_margin.value)} 元/吨（亏损）` },
    { k: '铬矿现货（天津港）', v: fmt(snap.daily.cr_ore_tianjin.value, 1), u: '元/吨度', date: snap.daily.cr_ore_tianjin.date, s: `钦州港 ${fmt(snap.daily.cr_ore_qinzhou.value, 1)} 元/吨度` },
    { k: '300系不锈钢周度库存', v: fmt(snap.weekly.ss_inv_300.value / 1e4, 1), u: '万吨', date: snap.weekly.ss_inv_300.date, s: `总库存 ${fmt(snap.weekly.ss_inv_total.value / 1e4, 1)} 万吨 · 源表滞后` },
    { k: '铬矿港口库存', v: fmt(snap.weekly.chrome_port_inv.value, 1), u: '万吨', date: snap.weekly.chrome_port_inv.date, s: `2026 年内变化 ${signed(chromeChg, 1)} 万吨` },
    { k: '镍铁库存（实物量）', v: fmt(snap.monthly.npi_inv_total.value, 2), u: '万吨', date: snap.monthly.npi_inv_total.date, s: `中高镍 ${fmt(snap.monthly.npi_inv_midhigh.value, 2)} 万吨 · 同比 ${pct(invYoy, 1)}` },
    { k: '300系不锈钢月产量', v: fmt(snap.monthly.ss_out_300.value / 1e4, 1), u: '万吨', date: snap.monthly.ss_out_300.date, s: `总产量 ${fmt(snap.monthly.ss_out_total.value / 1e4, 1)} 万吨 · 铬铁产量 ${fmt(snap.monthly.fecr_out_high.value / 1e4, 1)} 万吨` }
  ];
  document.getElementById('fund-snap').innerHTML = cards.map(c => `
    <div class="snap">
      <div class="k"><span>${c.k}</span><span class="num">${c.date.slice(5)}</span></div>
      <div class="v num">${c.v}<small>${c.u}</small></div>
      <div class="s">${c.s}</div>
    </div>`).join('');

  const fitMarginArr = d.ss300_margin_fit.filter(v => v !== null);
  const fitMarginLast = fitMarginArr.length ? fitMarginArr[fitMarginArr.length - 1] * 100 : null;
  setText('fund-cost-tag', `拟合现货利润率 ${pct(fitMarginLast, 1)} · 模型 R² ${fmt(f.cost_model.r2 * 100, 1)}%`);
  setText('fund-fecr-tag', `北方利润 ${signed(snap.daily.fecr_north_margin.value)} 元/吨`);
  setText('fund-npi-tag', `北方利润 ${signed(snap.daily.npi_north_margin.value)} 元/镍点`);

  /* 1 不锈钢成本与现货 */
  const c1 = mk('fund-cost-chart');
  c1.setOption(lineOpt(d.dates, [
    { name: '304/2B 现货', data: d.ss_spot_304, color: C.ink, width: 1.7 },
    { name: '拟合300系成本', data: d.ss300_cost_fit, color: C.copper, width: 1.7, dashed: true }
  ], { yfmt: v => (v / 1000).toFixed(1) + 'k' }));

  /* 2 铬铁成本利润 */
  const c2 = mk('fund-fecr-chart');
  c2.setOption(lineOpt(d.dates, [
    { name: '高碳铬铁内蒙价', data: d.fecr_price_north, color: C.ink, width: 1.7 },
    { name: '北方生产成本', data: d.fecr_cost_north, color: C.copper, width: 1.7, dashed: true }
  ], { yfmt: v => fmt(v) }));

  /* 3 镍铁成本利润 */
  const c3 = mk('fund-npi-chart');
  c3.setOption(lineOpt(d.dates, [
    { name: '高镍铁到厂价', data: d.npi_high, color: C.ink, width: 1.8 },
    { name: '北方成本', data: d.npi_north_cost, color: C.copper, width: 1.5, dashed: true },
    { name: '南方成本', data: d.npi_south_cost, color: C.teal, width: 1.5, dashed: true }
  ], { yfmt: v => fmt(v) }));

  /* 4 库存：双轴 */
  const invDates2 = w.dates, ssInv = w.ss_inv_300.map(v => v === null ? null : +(v / 1e4).toFixed(1));
  const c4 = mk('fund-inv-chart');
  c4.setOption({
    color: [C.copper, C.teal],
    tooltip: multiTip({ '300系不锈钢库存': ' 万吨', '铬矿港口库存': ' 万吨' }, { '300系不锈钢库存': 1, '铬矿港口库存': 1 }),
    legend: legendBase(),
    grid: { left: 12, right: 14, top: 30, bottom: 14, containLabel: true },
    xAxis: dateAxis(invDates2),
    yAxis: [
      valAxis({ axisLabel: { color: C.muted, fontSize: 10.5, formatter: v => v.toFixed(0) } }),
      Object.assign({}, valAxis({}), { axisLabel: { color: C.muted, fontSize: 10.5 }, splitLine: { show: false } })
    ],
    series: [
      { name: '300系不锈钢库存', type: 'line', data: ssInv, showSymbol: false, connectNulls: true, lineStyle: { width: 1.8 }, areaStyle: { color: 'rgba(180,98,50,.08)' } },
      { name: '铬矿港口库存', type: 'line', yAxisIndex: 1, data: w.chrome_port_inv, showSymbol: false, connectNulls: true, lineStyle: { width: 1.4, color: C.teal } }
    ]
  });

  /* 5 月度供给 */
  const npiSupply = m.dates.map((_, i) => {
    const a = m.npi_cn_total_metal[i], b = m.npi_import_metal[i];
    if (a === null || b === null) return null;
    return +((a + b) / 1e4).toFixed(2);
  });
  const ssOut300 = m.ss_out_300.map(v => v === null ? null : +(v / 1e4).toFixed(1));
  const c5 = mk('fund-monthly-chart');
  c5.setOption({
    color: [C.ink, C.copper],
    tooltip: multiTip({ '300系不锈钢月产量': ' 万吨', '中国NPI+镍铁进口(镍金属)': ' 万吨' }, { '300系不锈钢月产量': 1, '中国NPI+镍铁进口(镍金属)': 2 }),
    legend: legendBase(),
    grid: { left: 12, right: 14, top: 30, bottom: 14, containLabel: true },
    xAxis: { ...dateAxis(m.dates), axisLabel: { color: C.muted, fontSize: 10, formatter: v => v.slice(0, 7) } },
    yAxis: [
      valAxis({ axisLabel: { color: C.muted, fontSize: 10.5 } }),
      Object.assign({}, valAxis({}), { axisLabel: { color: C.muted, fontSize: 10.5 }, splitLine: { show: false } })
    ],
    series: [
      { name: '300系不锈钢月产量', type: 'bar', barMaxWidth: 16, data: ssOut300, itemStyle: { borderRadius: [3, 3, 0, 0], color: 'rgba(29,37,35,.72)' } },
      { name: '中国NPI+镍铁进口(镍金属)', type: 'line', yAxisIndex: 1, data: npiSupply, showSymbol: false, lineStyle: { width: 1.8, color: C.copper } }
    ]
  });

  /* 6 铬矿港口库存季节性 */
  const mmdd = x => x.slice(5);
  const byYear = {};
  w.dates.forEach((dt, i) => {
    const y = dt.slice(0, 4), v = w.chrome_port_inv[i];
    if (!['2023', '2024', '2025', '2026'].includes(y) || v === null) return;
    (byYear[y] = byYear[y] || []).push([mmdd(dt), v]);
  });
  const allDays = [...new Set(Object.values(byYear).flat().map(x => x[0]))].sort();
  const colors = { '2023': '#c9c1b2', '2024': '#8fb7b2', '2025': '#b68a2e', '2026': C.copper };
  const c6 = mk('fund-chrome-chart');
  c6.setOption({
    color: ['2023', '2024', '2025', '2026'].map(y => colors[y]),
    tooltip: tipBase({ formatter: ps => ps[0].axisValue + ps.map(x => `<br>${x.marker}${x.seriesName}年 <b>${fmt(x.value, 1)}</b> 万吨`).join('') }),
    legend: legendBase(),
    grid: { left: 12, right: 14, top: 30, bottom: 14, containLabel: true },
    xAxis: { ...AX, type: 'category', data: allDays, boundaryGap: false, axisLabel: { color: C.muted, fontSize: 10, interval: Math.floor(allDays.length / 8), formatter: v => v.slice(0, 5) } },
    yAxis: valAxis({ axisLabel: { color: C.muted, fontSize: 10.5 } }),
    series: ['2023', '2024', '2025', '2026'].filter(y => byYear[y]).map(y => {
      const mp = Object.fromEntries(byYear[y]);
      return { name: y, type: 'line', data: allDays.map(k => mp[k] === undefined ? null : mp[k]), showSymbol: false, connectNulls: true, lineStyle: { width: y === '2026' ? 2.1 : 1.2, type: y === '2026' ? 'solid' : 'solid' } };
    })
  });

  /* 驱动矩阵 */
  document.getElementById('matrix').innerHTML = ['SS', 'NI'].map(p => {
    const s = DATA.outright[p].signal;
    const rows = s.factor_table.map(r => `
      <div class="mx-row">
        <span>${r.factor}</span>
        <span class="mx-score ${r.tone}">${signed(r.score, 1)}</span>
        <span class="mx-reading">${r.reading}</span>
      </div>`).join('');
    const tone = s.code === 'long' ? 'bull' : (s.code === 'short' ? 'bear' : 'flat');
    return `<div class="card matrix-card">
      <h4>${p === 'SS' ? '不锈钢 SS' : '沪镍 NI'} · 多空驱动矩阵 <span class="tag ${tone}" style="font-family:var(--sans);font-size:11px;vertical-align:2px;margin-left:6px">${s.direction} ${signed(s.score, 1)}</span></h4>
      <p>各因子打分区间 −100 ~ +100；≥ +20 偏多，≤ −20 偏空，权重见单边策略拆解。</p>
      ${rows}
      <div class="mx-row" style="border-top:1px dashed var(--line)">
        <span style="font-weight:600">综合判断</span>
        <span class="mx-score ${s.code === 'long' ? 'bull' : (s.code === 'short' ? 'bear' : 'neutral')}">${signed(s.score, 1)}</span>
        <span class="mx-reading">${s.code === 'flat' ? (s.score > 0 ? '偏多倾斜，但未达到 ±25 开仓阈值，等待更强共振。' : '偏空倾斜，但未达到 ±25 开仓阈值。') : s.direction + '信号已触发，按规则执行并设置止损。'}</span>
      </div>
    </div>`;
  }).join('');
}

/* ============ 组合与对比 ============ */
function renderPortfolio() {
  const p = DATA.portfolio, st = p.stats;
  const colors = [C.ink, C.copper, C.teal, '#4f7cac', C.gold];
  const order = [
    { key: 'portfolio', label: '策略组合（等权）' },
    { key: '不锈钢单边', label: '不锈钢单边' },
    { key: '沪镍单边', label: '沪镍单边' },
    { key: 'SS-NI成本价差', label: 'SS-NI 成本价差套利' }
  ];
  const ch = mk('portfolio-chart');
  ch.setOption({
    color: colors,
    tooltip: tipBase({
      formatter: ps => ps[0].axisValue + '<br>' + ps.map(x => `${x.marker}${x.seriesName} <b>${fmt(x.value, 2)}</b>`).join('<br>')
    }),
    legend: { ...legendBase(), type: 'scroll', data: order.map(o => o.label), top: 0, right: 0 },
    grid: { left: 12, right: 18, top: 46, bottom: 16, containLabel: true },
    xAxis: dateAxis(p.dates),
    yAxis: valAxis({ axisLabel: { color: C.muted, fontSize: 10.5, formatter: v => v.toFixed(1) } }),
    series: order.map((o, i) => ({
      name: o.label, type: 'line', data: p.sleeves[o.key], showSymbol: false,
      lineStyle: { width: i === 0 ? 2.6 : 1.4, opacity: i === 0 ? 1 : 0.8 },
      z: i === 0 ? 5 : 2,
      areaStyle: i === 0 ? { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: 'rgba(29,37,35,.10)' }, { offset: 1, color: 'rgba(29,37,35,0)' }] } } : undefined
    }))
  });

  document.getElementById('portfolio-stats').innerHTML = `
    <div class="stat"><div class="k">组合年化</div><div class="v ${clsNum(st.ann_ret)}">${pct(st.ann_ret, 2)}</div><div class="s">日频再平衡</div></div>
    <div class="stat"><div class="k">夏普比率</div><div class="v ${clsNum(st.sharpe)}">${fmt(st.sharpe, 2)}</div><div class="s">年化波动 ${fmt(st.ann_vol, 1)}%</div></div>
    <div class="stat"><div class="k">最大回撤</div><div class="v bad">${pct(st.max_dd, 2)}</div><div class="s">组合层面</div></div>
    <div class="stat"><div class="k">累计收益</div><div class="v ${clsNum(st.total_ret)}">${pct(st.total_ret, 1)}</div><div class="s">${fmt(st.days)} 个交易日</div></div>
    <div class="stat"><div class="k">日胜率</div><div class="v">${fmt(st.win_rate, 1)}%</div><div class="s">正收益交易日占比</div></div>
    <div class="stat"><div class="k">子策略数</div><div class="v">3</div><div class="s">单边2 + SS-NI成本价差1</div></div>`;

  const rows = [
    { name: '不锈钢 SS 单边', sub: '单倍名义 · 2020-07 起', st: DATA.outright.SS.stats },
    { name: '沪镍 NI 单边', sub: '单倍名义 · 2020-07 起', st: DATA.outright.NI.stats },
    { name: 'SS-NI 成本价差套利', sub: '10手SS:4手NI · 2021-07 起', st: DATA.cross.ratio.stats }
  ];
  document.getElementById('compare-table').innerHTML = `
    <thead><tr><th>策略</th><th>年化</th><th>夏普</th><th>最大回撤</th><th>胜率</th><th>调仓</th></tr></thead>
    <tbody>${rows.map(r => `<tr>
      <td class="name">${r.name}<small>${r.sub}</small></td>
      <td class="${clsNum(r.st.ann_ret)}">${pct(r.st.ann_ret, 2)}</td>
      <td class="${clsNum(r.st.sharpe)}">${fmt(r.st.sharpe, 2)}</td>
      <td class="bad">${pct(r.st.max_dd, 2)}</td>
      <td>${fmt(r.st.win_rate, 1)}%</td>
      <td>${r.st.trades === null || r.st.trades === undefined ? '—' : r.st.trades}</td>
    </tr>`).join('')}</tbody>`;
}

function initFund() {
  renderFundamentals();
  renderPortfolio();
}
