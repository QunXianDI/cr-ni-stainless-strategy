/* ============ 镍系原料结构与配方 ============ */
function initRawmix() {
  const r = DATA.rawmix;
  if (!r) return;
  const c = r.current, d = r.daily, m = r.monthly;
  const priceDate = r.price_asof, monthDate = r.month_asof;

  const cards = [
    { k: '高镍铁 NPI', v: fmt(c.npi_high), u: '元/镍点', date: priceDate,
      s: `较纯镍 ${signed(c.npi_discount, 1)} 元/镍点（${pct(c.npi_discount_pct, 2)}）` },
    { k: '纯镍折算价', v: fmt(c.pure_ni, 1), u: '元/镍点', date: priceDate,
      s: `沪镍主力 ${fmt(DATA.market.NI.daily_close)} ÷ 100` },
    { k: 'FENI 水淬镍', v: fmt(c.feni), u: '元/镍点', date: priceDate,
      s: `较 NPI ${signed(c.npi_feni_spread)} 元/镍点 · 印尼 NPI 远期 ${fmt(c.indo_fwd, 1)}` },
    { k: 'NPI 成本利润', v: signed(c.npi_north_margin, 1), u: '元/镍点', date: priceDate,
      s: `北方成本 ${fmt(c.npi_north_cost, 1)} · 南方利润 ${signed(c.npi_south_margin, 1)}` },
    { k: '300系废钢使用占比', v: fmt(c.scrap_ratio_300, 1), u: '%', date: monthDate,
      s: `较上月 ${signed(c.scrap_ratio_300_chg, 1)}pct · 200系 ${fmt(c.scrap_ratio_200, 1)}%` },
    { k: '300系产量占比', v: fmt(c.share_300, 1), u: '%', date: monthDate,
      s: `11月 ${fmt(c.out_300, 1)} 万吨 · 同比 ${pct(c.out_300_yoy, 1)}` },
    { k: '镍需求当量', v: fmt(c.ni_demand_gross, 1), u: '万吨', date: monthDate,
      s: `原生镍需求 ${fmt(c.ni_demand_primary, 1)} 万吨 · 废钢替代 ${fmt(c.ni_scrap_saving, 1)} 万吨` },
    { k: 'NPI 库存', v: fmt(c.npi_inv, 2), u: '万吨', date: monthDate,
      s: `高镍铁 ${fmt(c.npi_high_phys, 1)} 万吨 · 低镍铁 ${fmt(c.npi_low_phys, 1)} 万吨` }
  ];
  document.getElementById('raw-summary').innerHTML = cards.map(x => `
    <div class="snap">
      <div class="k"><span>${x.k}</span><span class="num">${x.date.slice(5)}</span></div>
      <div class="v num">${x.v}<small>${x.u}</small></div>
      <div class="s">${x.s}</div>
    </div>`).join('');

  document.getElementById('raw-conclusion').innerHTML =
    `<div class="lead">当前用料结构结论 <span class="hint">价格 ${priceDate} · 产量/配方 ${monthDate}</span></div><div>${r.conclusion}</div>`;
  setText('raw-discount-tag', `折价 ${fmt(Math.abs(c.npi_discount), 1)} 元/镍点（${pct(c.npi_discount_pct, 1)}）`);
  setText('raw-scrap-tag', `300系 ${fmt(c.scrap_ratio_300, 1)}%（${signed(c.scrap_ratio_300_chg, 1)}pct）`);
  document.getElementById('raw-note').innerHTML = `<b>口径与说明：</b>${r.note}`;

  /* 1 镍系原料折镍点价格 */
  const c1 = mk('raw-price-chart');
  c1.setOption(lineOpt(d.dates, [
    { name: '高镍铁 NPI', data: d.npi_high, color: C.copper, width: 1.85 },
    { name: '纯镍折算', data: d.pure_ni, color: C.ink, width: 1.6 },
    { name: 'FENI 水淬镍', data: d.feni, color: C.teal, width: 1.35 },
    { name: '印尼 NPI 远期', data: d.npi_indo, color: C.gold, width: 1.35, dashed: true }
  ]));

  /* 2 NPI 较纯镍折价（双轴） */
  const c2 = mk('raw-discount-chart');
  c2.setOption({
    color: [C.copper, C.teal],
    tooltip: multiTip({ 'NPI 较纯镍折价': ' 元/镍点', '折价率': '%' }, { 'NPI 较纯镍折价': 1, '折价率': 2 }),
    legend: legendBase(),
    grid: { left: 12, right: 52, top: 30, bottom: 14, containLabel: true },
    xAxis: dateAxis(d.dates),
    yAxis: [
      valAxis({ axisLabel: { color: C.muted, fontSize: 10.5, formatter: v => fmt(v) } }),
      valAxis({ splitLine: { show: false }, axisLabel: { color: C.muted, fontSize: 10.5, formatter: v => fmt(v, 0) + '%' } })
    ],
    series: [
      { name: 'NPI 较纯镍折价', type: 'line', data: d.npi_discount, showSymbol: false, connectNulls: true,
        lineStyle: { width: 1.6 }, areaStyle: { color: 'rgba(180,98,50,.10)' } },
      { name: '折价率', type: 'line', yAxisIndex: 1, data: d.npi_discount_pct, showSymbol: false, connectNulls: true,
        lineStyle: { width: 1.35, type: 'dashed' } }
    ]
  });

  /* 3 不锈钢分系产量结构（堆叠柱 + 占比线） */
  const c3 = mk('raw-output-chart');
  const barAxis = Object.assign({}, AX, { type: 'category', data: m.dates, boundaryGap: true,
    axisLabel: { color: C.muted, fontSize: 10.5, hideOverlap: true } });
  c3.setOption({
    tooltip: multiTip({ '200系': ' 万吨', '300系': ' 万吨', '400系': ' 万吨', '300系占比': '%' },
      { '200系': 1, '300系': 1, '400系': 1, '300系占比': 1 }),
    legend: legendBase(),
    grid: { left: 12, right: 46, top: 30, bottom: 14, containLabel: true },
    xAxis: barAxis,
    yAxis: [
      valAxis({ axisLabel: { color: C.muted, fontSize: 10.5, formatter: v => fmt(v) + '万吨' } }),
      valAxis({ splitLine: { show: false }, axisLabel: { color: C.muted, fontSize: 10.5, formatter: v => fmt(v) + '%' } })
    ],
    series: [
      { name: '200系', type: 'bar', stack: 'out', barMaxWidth: 16, data: m.out_200, itemStyle: { color: C.copper2 } },
      { name: '300系', type: 'bar', stack: 'out', barMaxWidth: 16, data: m.out_300, itemStyle: { color: C.copper } },
      { name: '400系', type: 'bar', stack: 'out', barMaxWidth: 16, data: m.out_400, itemStyle: { color: '#c9b99f' } },
      { name: '300系占比', type: 'line', yAxisIndex: 1, data: m.share_300, showSymbol: false, smooth: false,
        lineStyle: { width: 1.5, color: C.ink }, itemStyle: { color: C.ink } }
    ]
  });

  /* 4 废不锈钢使用占比 */
  const c4 = mk('raw-scrap-chart');
  c4.setOption(lineOpt(m.dates, [
    { name: '300系废钢占比', data: m.scrap_ratio_300, color: C.copper, width: 1.8 },
    { name: '200系废钢占比', data: m.scrap_ratio_200, color: C.teal, width: 1.5 },
    { name: '400系废钢占比', data: m.scrap_ratio_400, color: C.gold, width: 1.4, dashed: true }
  ], { yfmt: v => fmt(v) + '%' }));

  /* 5 国产 NPI 产量与库存（堆叠柱 + 右轴库存线） */
  const c5 = mk('raw-supply-chart');
  c5.setOption({
    tooltip: multiTip({ '高镍铁实物量': ' 万吨', '低镍铁实物量': ' 万吨', 'NPI 库存': ' 万吨' },
      { '高镍铁实物量': 2, '低镍铁实物量': 2, 'NPI 库存': 2 }),
    legend: legendBase(),
    grid: { left: 12, right: 46, top: 30, bottom: 14, containLabel: true },
    xAxis: barAxis,
    yAxis: [
      valAxis({ axisLabel: { color: C.muted, fontSize: 10.5, formatter: v => fmt(v) + '万吨' } }),
      valAxis({ splitLine: { show: false }, axisLabel: { color: C.muted, fontSize: 10.5, formatter: v => fmt(v) + '万吨' } })
    ],
    series: [
      { name: '高镍铁实物量', type: 'bar', stack: 'npi', barMaxWidth: 16, data: m.npi_high_phys, itemStyle: { color: C.copper } },
      { name: '低镍铁实物量', type: 'bar', stack: 'npi', barMaxWidth: 16, data: m.npi_low_phys, itemStyle: { color: C.copper2 } },
      { name: 'NPI 库存', type: 'line', yAxisIndex: 1, data: m.npi_inv, showSymbol: false,
        lineStyle: { width: 1.5, color: C.teal }, itemStyle: { color: C.teal } }
    ]
  });

  /* 6 镍需求当量与废钢替代 */
  const c6 = mk('raw-demand-chart');
  c6.setOption(lineOpt(m.dates, [
    { name: '镍需求当量', data: m.ni_demand_gross, color: C.copper, width: 1.8 },
    { name: '原生镍需求', data: m.ni_demand_primary, color: C.teal, width: 1.7 },
    { name: '废钢替代量', data: m.ni_scrap_saving, color: C.gold, width: 1.4, dashed: true, area: 'rgba(182,138,46,.10)' }
  ], { yfmt: v => fmt(v) + '万吨' }));
}
