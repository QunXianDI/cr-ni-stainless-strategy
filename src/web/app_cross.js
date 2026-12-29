/* ============ 跨品种套利 ============ */
function multiTip(unitMap, digitsMap) {
  return tipBase({
    formatter: ps => ps[0].axisValue + ps.map(x => {
      const d = digitsMap && digitsMap[x.seriesName] !== undefined ? digitsMap[x.seriesName] : 0;
      const u = unitMap && unitMap[x.seriesName] ? unitMap[x.seriesName] : '';
      return `<br>${x.marker}${x.seriesName} <b>${fmt(x.value, d)}${u}</b>`;
    }).join('')
  });
}

function renderCross() {
  const cross = DATA.cross;
  renderRatio(cross.ratio);
  renderCostAnchor(cross.cost_anchor);
  renderNpiNi(cross.npi_ni);
}

function renderRatio(r) {
  const c = r.current, st = r.stats;
  const active = c.signal_code !== 'flat';
  let trig;
  const ez = (c.params && c.params.entry_z !== undefined ? c.params.entry_z : 1.6).toFixed(1);
  const xz = (c.params && c.params.exit_z !== undefined ? c.params.exit_z : 0.3).toFixed(1);
  if (c.signal_code === 'short_ss') trig = `<b>当前持仓：</b>成本价差率处于 −${ez}σ 下方，SS 相对纯镍偏贵，持有空 SS / 多 NI，等待价差率回升至 −${xz}σ 以上离场。`;
  else if (c.signal_code === 'long_ss') trig = `<b>当前持仓：</b>成本价差率处于 +${ez}σ 上方，SS 相对纯镍偏便宜，持有多 SS / 空 NI，等待价差率回落至 +${xz}σ 以下离场。`;
  else trig = `<b>暂未触发：</b>成本价差率位于均值附近，等待 z 进入 ±${ez}σ 区间。`;
  document.getElementById('ratio-info').innerHTML = `
    <h3>① SS-NI 成本价差套利</h3>
    <div class="desc">成本价差 = 纯镍价格（NI/100）− 不锈钢隐含镍成本［(SS − 0.36×高碳铬铁 − 2600) / 8］；等价合理 SS 价 = 8%×NI + 0.36×FeCr + 2600。取成本价差率（成本价差 / 纯镍价格）的 250 日 z-score，±${ez}σ 入场、±${xz}σ 离场；每吨 SS 含镍 8%，对冲 0.08 吨 NI（10 手 SS 配 4 手 NI）。</div>
    <div class="cross-big"><b class="num">z ${signed(c.z, 2)}</b><span class="tag ${active ? 'copper' : 'flat'}">${c.signal}</span></div>
    <div class="cross-metrics">
      <div class="kv"><div class="k">成本价差 / 价差率</div><div class="v num">${fmt(c.spread, 1)} <small style="font-size:12px;color:var(--muted)">元/镍点</small></div><div class="s">纯镍 ${fmt(c.pure_ni, 1)} − 隐含镍成本 ${fmt(c.ni_cost_implied, 0)} · 价差率 ${pct(c.spread_rate_pct, 2)}</div></div>
      <div class="kv"><div class="k">SS 合理成本价</div><div class="v num">${fmt(c.fair_ss)}</div><div class="s">SS ${fmt(c.ss)} · 溢价 ${pct(c.premium_pct, 2)}（${signed(c.premium)} 元/吨）</div></div>
      <div class="kv"><div class="k">策略年化（总名义归一）</div><div class="v num ${clsNum(st.ann_ret)}">${pct(st.ann_ret, 2)}</div><div class="s">2021-07 起 · 波动 ${fmt(st.ann_vol, 1)}%</div></div>
      <div class="kv"><div class="k">夏普 / 最大回撤</div><div class="v num">${fmt(st.sharpe, 2)} <small style="font-size:12px;color:var(--muted)">/ ${pct(st.max_dd, 1)}</small></div><div class="s">胜率 ${fmt(st.win_rate, 1)}% · 调仓 ${st.trades} 次</div></div>
    </div>
    <div class="hedge-box"><b>手数配比：</b>${c.hedge_lots}<br><span class="hint">${c.hedge_notional}（NI 名义占 SS ${fmt(c.hedge_ratio_pct, 1)}%，按 8% 镍含量配比，非等价值）</span></div>
    <div class="logic-note">${trig}<br>${c.note}；成本按单边 3bp 计入，收益按总名义（1 + 0.08×NI/SS）归一。</div>`;

  if (charts['ratio-chart']) { try { charts['ratio-chart'].dispose(); } catch (e) {} delete charts['ratio-chart']; }
  const ch = mk('ratio-chart');
  const sName = '成本价差（元/镍点）';
  ch.setOption({
    color: [C.copper, C.teal],
    tooltip: multiTip({ [sName]: ' 元/镍点', '成本价差率 z': '' }, { [sName]: 1, '成本价差率 z': 2 }),
    legend: { ...legendBase(), data: [sName, '成本价差率 z'] },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    grid: [
      { left: 14, right: 18, top: 30, height: 172 },
      { left: 14, right: 18, top: 238, height: 72 }
    ],
    xAxis: [
      Object.assign({}, dateAxis(r.dates), { gridIndex: 0, axisLabel: { show: false } }),
      Object.assign({}, dateAxis(r.dates), { gridIndex: 1, axisLabel: { color: C.muted, fontSize: 10, hideOverlap: true } })
    ],
    yAxis: [
      valAxis({ gridIndex: 0, axisLabel: { color: C.muted, fontSize: 10.5, formatter: v => v.toFixed(0) } }),
      Object.assign({}, valAxis({ gridIndex: 1, scale: false, min: -4.5, max: 4.5 }), { axisLabel: { color: C.muted, fontSize: 10 }, splitNumber: 2 })
    ],
    series: [
      { name: sName, type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: r.spread, showSymbol: false, lineStyle: { width: 1.7 },
        areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: 'rgba(180,98,50,.16)' }, { offset: 1, color: 'rgba(180,98,50,.01)' }] } } },
      { name: '成本价差率 z', type: 'line', xAxisIndex: 1, yAxisIndex: 1, data: r.z, showSymbol: false, lineStyle: { width: 1.5, color: C.teal },
        markLine: { silent: true, symbol: 'none', label: { show: false }, lineStyle: { color: 'rgba(29,37,35,.22)', type: 'dashed' }, data: [{ yAxis: 2 }, { yAxis: -2 }, { yAxis: 0 }] } }
    ]
  });
}

function renderCostAnchor(ca) {
  const c = ca.current;
  const active = Math.abs(c.z) >= 2;
  let sig = '成本附近 · 观望';
  if (c.z >= 2) sig = 'SS 相对成本偏高';
  else if (c.z <= -2) sig = 'SS 相对成本偏低';
  document.getElementById('cost-info').innerHTML = `
    <h3>② 成本公式拆解与 SS 合理价（估值验证）</h3>
    <div class="desc">按成本价差法同一公式拆分：SS 合理价 = 8%×纯镍价 + 0.36×高碳铬铁 + 2600 元/吨其他成本。比较 SS 期货相对合理价的溢价，用于验证策略①成本价差信号的估值位置。</div>
    <div class="cross-big"><b class="num">${pct(c.premium_pct, 2)}</b><span class="tag ${active ? 'copper' : 'flat'}">${sig}</span></div>
    <div class="cross-metrics">
      <div class="kv"><div class="k">SS 合理成本价</div><div class="v num">${fmt(c.fair_ss)}</div><div class="s">元/吨</div></div>
      <div class="kv"><div class="k">SS 期货 / 溢价</div><div class="v num">${fmt(c.ss)}</div><div class="s">${signed(c.premium)} 元/吨（${pct(c.premium_pct, 2)}）</div></div>
      <div class="kv"><div class="k">溢价率 z-score</div><div class="v num">${fmt(c.z, 2)}</div><div class="s">历史分位 ${fmt(c.premium_pctile, 1)}%</div></div>
      <div class="kv"><div class="k">成本构成（按合理价）</div><div class="v num">镍 ${fmt(c.ni_cost_share_pct, 1)}%</div><div class="s">镍 ${fmt(c.ni_cost_total)} · 铬 ${fmt(c.cr_cost)} · 其他 ${fmt(c.other_cost)} 元/吨</div></div>
    </div>
    <div class="hedge-box"><b>成本拆解：</b>镍 ${fmt(c.ni_cost_share_pct, 1)}% · 铬 ${fmt(c.cr_cost_share_pct, 1)}% · 其他 ${fmt(c.other_cost_share_pct, 1)}%<br><span class="hint">纯镍 ${fmt(c.pure_ni, 1)} 元/镍点 vs SS 隐含镍成本 ${fmt(c.ni_cost_implied, 0)} 元/镍点；对冲比 10 手 SS : 4 手 NI（与①同口径）</span></div>
    <div class="logic-note">${active ? (c.z >= 2 ? '<b>提示：</b>SS 相对合理成本偏高，与①的价差率低位/空 SS 方向一致。' : '<b>提示：</b>SS 相对合理成本偏低，与①的价差率高位/多 SS 方向一致。') : '<b>当前：</b>SS 相对合理成本溢价 ' + pct(c.premium_pct, 2) + '，处于均衡区间，估值无极端偏离。'}<br>${c.note}</div>`;

  if (charts['cost-chart']) { try { charts['cost-chart'].dispose(); } catch (e) {} delete charts['cost-chart']; }
  const ch = mk('cost-chart');
  ch.setOption({
    color: [C.ink, C.copper, C.teal],
    tooltip: multiTip({ 'SS 期货': ' 元/吨', '拟合成本': ' 元/吨', '溢价率 z': '' }, { 'SS 期货': 0, '拟合成本': 0, '溢价率 z': 2 }),
    legend: { ...legendBase(), data: ['SS 期货', '拟合成本', '溢价率 z'] },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    grid: [
      { left: 14, right: 18, top: 30, height: 172 },
      { left: 14, right: 18, top: 238, height: 72 }
    ],
    xAxis: [
      Object.assign({}, dateAxis(ca.dates), { gridIndex: 0, axisLabel: { show: false } }),
      Object.assign({}, dateAxis(ca.dates), { gridIndex: 1, axisLabel: { color: C.muted, fontSize: 10, hideOverlap: true } })
    ],
    yAxis: [
      valAxis({ gridIndex: 0, axisLabel: { color: C.muted, fontSize: 10.5, formatter: v => (v / 1000).toFixed(1) + 'k' } }),
      Object.assign({}, valAxis({ gridIndex: 1, scale: false, min: -4, max: 4 }), { axisLabel: { color: C.muted, fontSize: 10 }, splitNumber: 2, splitLine: { show: false } })
    ],
    series: [
      { name: 'SS 期货', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: ca.ss, showSymbol: false, lineStyle: { width: 1.7 } },
      { name: '拟合成本', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: ca.fair, showSymbol: false, lineStyle: { width: 1.8, type: 'dashed', color: C.copper } },
      { name: '溢价率 z', type: 'line', xAxisIndex: 1, yAxisIndex: 1, data: ca.z, showSymbol: false, lineStyle: { width: 1.4, color: C.teal },
        markLine: { silent: true, symbol: 'none', label: { show: false }, lineStyle: { color: 'rgba(29,37,35,.22)', type: 'dashed' }, data: [{ yAxis: 2 }, { yAxis: -2 }, { yAxis: 0 }] } }
    ]
  });
}

function renderNpiNi(n) {
  const c = n.current, pctile = c.hist_pctile;
  const tone = c.signal_code === 'long' ? 'bull' : (c.signal_code === 'short' ? 'bear' : 'copper');
  document.getElementById('npi-info').innerHTML = `
    <h3>③ NPI—沪镍折算价差监控</h3>
    <div class="desc">高镍铁到厂价按镍点折算为纯镍价格（×100），与沪镍期货比较，衡量镍产业链原料端对盘面的成本支撑。</div>
    <div class="cross-big"><b class="num">${pct(c.premium_pct, 2)}</b><span class="tag ${tone}">${c.signal}</span></div>
    <div class="cross-metrics">
      <div class="kv"><div class="k">沪镍主力</div><div class="v num">${fmt(c.ni)}</div><div class="s">元/吨</div></div>
      <div class="kv"><div class="k">NPI 纯镍折算价</div><div class="v num">${fmt(c.npi_equiv)}</div><div class="s">元/吨 · 高镍铁 ${fmt(DATA.market.SS.fundamentals.npi_high.value)} 元/镍点</div></div>
      <div class="kv"><div class="k">升水 / 250日 z</div><div class="v num">${signed(c.premium)} <small style="font-size:12px;color:var(--muted)">/ ${fmt(c.z, 2)}</small></div><div class="s">升水 ${pct(c.premium_pct, 2)}</div></div>
      <div class="kv"><div class="k">历史均值 / 当前分位</div><div class="v num">${fmt(c.hist_mean_pct, 1)}% <small style="font-size:12px;color:var(--muted)">/ ${fmt(pctile, 1)}%</small></div><div class="s">2020 年以来</div></div>
    </div>
    <div class="logic-note"><b>监控结论：</b>沪镍对镍铁的升水目前处于历史极低分位（${fmt(pctile, 1)}%），原料端成本支撑较强；但印尼 NPI 产能持续扩张使升水中枢结构性下移，<b>不宜简单按历史均值做多升水</b>。该指标仅作单边 NI 估值参考，未单独回测。<br>${c.note}</div>`;

  if (charts['npi-chart']) { try { charts['npi-chart'].dispose(); } catch (e) {} delete charts['npi-chart']; }
  const ch = mk('npi-chart');
  ch.setOption({
    color: [C.ink, C.copper, C.teal],
    tooltip: multiTip({ '沪镍': ' 元/吨', 'NPI折算': ' 元/吨', '升水率': '%' }, { '沪镍': 0, 'NPI折算': 0, '升水率': 2 }),
    legend: { ...legendBase(), data: ['沪镍', 'NPI折算', '升水率'] },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    grid: [
      { left: 14, right: 18, top: 30, height: 172 },
      { left: 14, right: 18, top: 238, height: 72 }
    ],
    xAxis: [
      Object.assign({}, dateAxis(n.dates), { gridIndex: 0, axisLabel: { show: false } }),
      Object.assign({}, dateAxis(n.dates), { gridIndex: 1, axisLabel: { color: C.muted, fontSize: 10, hideOverlap: true } })
    ],
    yAxis: [
      valAxis({ gridIndex: 0, axisLabel: { color: C.muted, fontSize: 10.5, formatter: v => (v / 1000).toFixed(0) + 'k' } }),
      Object.assign({}, valAxis({ gridIndex: 1, scale: false }), { axisLabel: { color: C.muted, fontSize: 10 }, splitNumber: 2, splitLine: { show: false } })
    ],
    series: [
      { name: '沪镍', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: n.ni, showSymbol: false, lineStyle: { width: 1.7 } },
      { name: 'NPI折算', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: n.npi_equiv, showSymbol: false, lineStyle: { width: 1.7, color: C.copper } },
      { name: '升水率', type: 'line', xAxisIndex: 1, yAxisIndex: 1, data: n.premium_pct, showSymbol: false, lineStyle: { width: 1.4, color: C.teal },
        markLine: { silent: true, symbol: 'none', label: { show: false }, lineStyle: { color: 'rgba(29,37,35,.22)', type: 'dashed' }, data: [{ yAxis: 0 }] } }
    ]
  });
}

function initCross() { renderCross(); }
