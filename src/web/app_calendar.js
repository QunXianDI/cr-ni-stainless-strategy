/* ============ 跨月套利 v2：无风险窗口 + 主力/次主力价差 + 基本面近远月强弱 ============ */
let calCurrent = 'SS';

function switchCalendar(p) {
  calCurrent = p;
  document.querySelectorAll('#cal-tabs button').forEach(b => b.classList.toggle('on', b.dataset.p === p));
  renderCalendar(p);
}

function renderCalendar(product) {
  ['term-chart', 'pair-chart'].forEach(id => {
    if (charts[id]) { try { charts[id].dispose(); } catch (e) {} delete charts[id]; }
  });
  const cal = DATA.calendar[product];
  const mn = cal.main_next;
  const rt = DATA.market[product].realtime;

  /* ---------- 期限结构 ---------- */
  setText('term-sub', `实时快照 ${rt.ticktime.slice(5, 16)} · 主力 ${rt.main_contract} · 元/吨`);
  const curve = rt.curve;
  const term = mk('term-chart');
  term.setOption({
    tooltip: tipBase({
      formatter: p => {
        const it = p[0], row = curve[p[0].dataIndex];
        return `${it.axisValue}<br>价格 <b>${fmt(it.value)}</b> 元/吨<br>持仓 ${fmt(row.oi)} 手 · 成交 ${fmt(row.volume)} 手${row.is_main ? '<br><span style="color:#b46232">● 主力合约</span>' : ''}`;
      }
    }),
    grid: { left: 12, right: 18, top: 24, bottom: 24, containLabel: true },
    xAxis: Object.assign({}, AX, { type: 'category', data: curve.map(c => c.contract), axisLabel: { color: C.muted, fontSize: 10.5, interval: 0 } }),
    yAxis: valAxis({ axisLabel: { color: C.muted, fontSize: 10.5, formatter: v => fmt(v) } }),
    series: [{
      type: 'line', symbol: 'circle', lineStyle: { width: 2.2, color: C.teal },
      areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: 'rgba(31,107,102,.16)' }, { offset: 1, color: 'rgba(31,107,102,.01)' }] } },
      data: curve.map(c => ({
        value: c.price,
        symbolSize: c.is_main ? 11 : 6,
        itemStyle: { color: c.is_main ? C.copper : C.teal, borderColor: C.card, borderWidth: 2 },
        label: { show: c.is_main, position: 'top', formatter: '主力', color: C.copper, fontSize: 10.5, fontWeight: 600 }
      }))
    }]
  });

  /* ---------- 无风险窗口监控 ---------- */
  const pctOfCarry = Math.max(0, Math.min(100, mn.full_carry > 0 ? mn.carry_annual / mn.full_carry * 100 : 0));
  const arbTag = mn.arb_window ? '<span class="tag bull">窗口开启</span>' : '<span class="tag neutral">未开启</span>';
  document.getElementById('arb-panel').innerHTML = `
    <div class="arb-head">
      <div><h4 class="mini-title">无风险窗口监控 · ${mn.near} / ${mn.far}</h4>
        <p class="mini-sub">远月升水覆盖资金+仓储+交割成本时，可买近卖远持有到期锁定无风险价差</p></div>
      ${arbTag}
    </div>
    <div class="arb-big">
      <b class="num">${mn.arb_window ? '已开启' : '还差 ' + fmt(mn.arb_gap_points) + ' 元/吨'}</b>
      <small>${mn.arb_window ? '可锁定超额 ' + fmt(-mn.arb_gap_points) + ' 元/吨' : '当前远月升水尚不足以覆盖持有成本'}</small>
    </div>
    <div class="arb-progress">
      <div class="arb-bar"><i style="width:${pctOfCarry.toFixed(1)}%"></i><em style="left:100%"></em></div>
      <div class="arb-scale"><span>当前年化升水 ${fmt(mn.carry_annual, 2)}%</span><span>全额持有成本 ${fmt(mn.full_carry, 1)}%</span></div>
    </div>
    <div class="cross-metrics" style="margin:2px 0 0">
      <div class="kv"><div class="k">近月 ${mn.near} / 远月 ${mn.far}</div><div class="v num">${fmt(mn.near_price)} <small style="font-size:12px;color:var(--muted)">/ ${fmt(mn.far_price)}</small></div><div class="s">元/吨 · 当前价差 ${signed(mn.spread, 0)}（近−远）</div></div>
      <div class="kv"><div class="k">理论持有成本 / 远月上限</div><div class="v num">${fmt(mn.carry_cost_points, 1)} <small style="font-size:12px;color:var(--muted)">/ ${fmt(mn.far_ceiling, 0)}</small></div><div class="s">元/吨 · 交割等一次性成本 ${fmt(mn.arb_cost)} 元/吨</div></div>
      <div class="kv"><div class="k">价差 z-score</div><div class="v num">${signed(mn.z, 2)}</div><div class="s">40日滚动 · ${mn.signal}</div></div>
      <div class="kv"><div class="k">基本面近远月评分</div><div class="v num ${mn.fundamental_score > 0 ? 'good' : (mn.fundamental_score < 0 ? 'bad' : '')}">${signed(mn.fundamental_score, 1)}</div><div class="s">${cal.fundamental.label}</div></div>
    </div>
    <div class="logic-note" style="margin-top:0;padding-top:10px">${mn.reason}</div>`;

  /* ---------- 主力—次主力价差详情 ---------- */
  setText('pair-detail-title', `主力—次主力 ${mn.near} / ${mn.far} · 价差（近−远）`);
  const tone = mn.signal_code === 'long' || mn.signal_code === 'arb' ? 'bull' : (mn.signal_code === 'short' ? 'bear' : 'flat');
  document.getElementById('pair-kv').innerHTML = `
    <div class="kv"><div class="k">当前价差（近−远）</div><div class="v num">${signed(mn.spread, 0)}</div><div class="s">日变动 ${signed(mn.spread_chg, 0)} 元/吨 · ${mn.near_price} / ${mn.far_price}</div></div>
    <div class="kv"><div class="k">价差 z-score</div><div class="v num ${Math.abs(mn.z) >= 1.5 ? '' : ''}">${fmt(mn.z, 2)}</div><div class="s"><span class="tag ${tone}">${mn.signal}</span></div></div>
    <div class="kv"><div class="k">年化升水 / 持有成本</div><div class="v num">${fmt(mn.carry_annual, 2)}% <small style="font-size:12px;color:var(--muted)">/ ${fmt(mn.full_carry, 1)}%</small></div><div class="s">${mn.carry_gap >= 0 ? '升水低于持有成本' : '升水高于持有成本'}</div></div>
    <div class="kv"><div class="k">距无风险窗口</div><div class="v num">${fmt(mn.arb_gap_points)} <small style="font-size:12px;color:var(--muted)">元/吨</small></div><div class="s">${mn.arb_status} · 理论成本 ${fmt(mn.carry_cost_points, 1)} 元/吨</div></div>
    <div class="kv"><div class="k">流动性 / 双边持仓</div><div class="v num">${fmt(mn.liquidity)}</div><div class="s">20日均量（最小腿）· 持仓 ${fmt(mn.open_interest)} 手</div></div>
    <div class="kv"><div class="k">基本面共振判断</div><div class="v num">${mn.resonance}</div><div class="s">近远月评分 ${signed(mn.fundamental_score, 1)} · ${cal.fundamental.label}</div></div>`;
  document.getElementById('pair-notes').innerHTML = `<b>解读：</b>${mn.reason}<br><span class="hint">主力/次主力按 5 日平均持仓量识别（截至 ${DATA.meta.futures_date}）；z≥1.5 反套（卖近买远），z≤−1.5 正套（买近卖远），±0.3 离场；基本面评分与信号同向为「共振」、反向为「背离」。</span>`;

  const ch = mk('pair-chart');
  const c = mn.chart;
  ch.setOption({
    color: [C.ink, C.copper, '#9aa39b', '#9aa39b', C.teal],
    tooltip: tipBase({
      formatter: ps => ps[0].axisValue + ps.filter(x => x.seriesName !== '上轨' && x.seriesName !== '下轨').map(x => `<br>${x.marker}${x.seriesName} <b>${x.seriesName === 'z-score' ? fmt(x.value, 2) : signed(x.value, 1)}</b>`).join('')
    }),
    legend: { ...legendBase(), data: ['价差', '均值', 'z-score'], top: 0 },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    grid: [
      { left: 14, right: 18, top: 32, height: 170 },
      { left: 14, right: 18, top: 238, height: 62 }
    ],
    xAxis: [
      Object.assign({}, dateAxis(c.dates), { gridIndex: 0, axisLabel: { show: false } }),
      Object.assign({}, dateAxis(c.dates), { gridIndex: 1, axisLabel: { color: C.muted, fontSize: 10, hideOverlap: true } })
    ],
    yAxis: [
      valAxis({ gridIndex: 0, axisLabel: { color: C.muted, fontSize: 10.5, formatter: v => signed(v, 0) } }),
      Object.assign({}, valAxis({ gridIndex: 1, scale: false, min: -4, max: 4 }), { axisLabel: { show: false }, splitNumber: 2, splitLine: { show: false } })
    ],
    series: [
      { name: '上轨', type: 'line', data: c.upper, showSymbol: false, xAxisIndex: 0, yAxisIndex: 0, lineStyle: { width: 1, type: 'dashed', color: 'rgba(180,70,61,.55)' } },
      { name: '下轨', type: 'line', data: c.lower, showSymbol: false, xAxisIndex: 0, yAxisIndex: 0, lineStyle: { width: 1, type: 'dashed', color: 'rgba(47,125,92,.55)' } },
      { name: '均值', type: 'line', data: c.mean, showSymbol: false, xAxisIndex: 0, yAxisIndex: 0, lineStyle: { width: 1.1, type: 'dotted', color: C.copper } },
      { name: '价差', type: 'line', data: c.spread, showSymbol: false, xAxisIndex: 0, yAxisIndex: 0, lineStyle: { width: 1.9, color: C.ink }, areaStyle: { color: 'rgba(29,37,35,.05)' } },
      { name: 'z-score', type: 'line', data: c.z, showSymbol: false, xAxisIndex: 1, yAxisIndex: 1, lineStyle: { width: 1.4, color: C.teal },
        markLine: { silent: true, symbol: 'none', label: { show: false }, lineStyle: { color: 'rgba(29,37,35,.22)', type: 'dashed' }, data: [{ yAxis: 1.5 }, { yAxis: -1.5 }, { yAxis: 0 }] } }
    ]
  });

  /* ---------- 基本面近远月强弱（两款品种并列） ---------- */
  document.getElementById('nf-grid').innerHTML = ['SS', 'NI'].map(key => {
    const f = DATA.calendar[key].fundamental;
    const sc = Math.max(-100, Math.min(100, f.score));
    const barStyle = sc >= 0 ? `left:50%;width:${(sc / 2).toFixed(1)}%;background:linear-gradient(90deg,#e2a39c,${C.up})` : `right:50%;width:${(-sc / 2).toFixed(1)}%;background:linear-gradient(270deg,#8fcbb2,${C.down})`;
    const comps = f.components.map(cp => {
      const stale = !cp.active;
      const bcol = stale ? C.muted : (cp.score >= 10 ? C.up : (cp.score <= -10 ? C.down : C.ink));
      return `<div class="nf-comp ${stale ? 'stale' : ''}">
        <span>${cp.name}<small style="color:#9aa09a"> ${cp.weight}%</small></span>
        <b style="color:${bcol}">${stale ? '滞后' : signed(cp.score, 0)}</b>
        <span class="reading">${cp.reading}</span>
      </div>`;
    }).join('');
    return `<div class="nf-card">
      <div class="nf-top"><span class="nf-name">${key === 'SS' ? '不锈钢 SS' : '沪镍 NI'}</span><span class="tag ${f.tone}">${f.tone === 'bull' ? '近月偏强' : (f.tone === 'bear' ? '远月偏强' : '均衡')}</span></div>
      <div class="nf-score-row"><span class="nf-score num ${f.score > 0 ? 'good' : (f.score < 0 ? 'bad' : '')}">${signed(f.score, 1)}</span><span class="nf-label">${f.label}<br>截至 ${f.date}</span></div>
      <div class="nf-meter"><i style="${barStyle}"></i></div>
      ${comps}
    </div>`;
  }).join('');

  /* ---------- 历史验证与研究结论 ---------- */
  const ssH = DATA.calendar.SS.history, niH = DATA.calendar.NI.history;
  const hs = product === 'SS' ? ssH : niH;
  document.getElementById('cal-research').innerHTML = `
    <div class="card-title-row"><div><h4 class="mini-title">历史验证与研究结论</h4><p class="mini-sub">2024-01 至今 · 保证金口径 · 已计双边滑点手续费</p></div><span class="tag warn">未纳入组合</span></div>
    <div class="research-stats">
      <div class="kv"><div class="k">纯 z 均值回归 · 年化</div><div class="v num ${clsNum(hs.base_stats.ann_ret)}">${pct(hs.base_stats.ann_ret, 2)}</div><div class="s">夏普 ${fmt(hs.base_stats.sharpe, 2)} · ${hs.base_stats.trades} 次</div></div>
      <div class="kv"><div class="k">+ 基本面过滤 · 年化</div><div class="v num ${clsNum(hs.stats.ann_ret)}">${pct(hs.stats.ann_ret, 2)}</div><div class="s">夏普 ${fmt(hs.stats.sharpe, 2)} · 回撤 ${pct(hs.stats.max_dd, 1)}</div></div>
    </div>
    <div class="research-note">
      <b>结论：</b>主力—次主力价差扣除成本后缺乏稳定的统计套利收益。2024 年以来纯 z 策略 SS 年化 ${pct(ssH.base_stats.ann_ret, 1)}、NI 年化 ${pct(niH.base_stats.ann_ret, 1)}；加入基本面过滤后 SS ${pct(ssH.stats.ann_ret, 1)}、NI ${pct(niH.stats.ann_ret, 1)}。<br>
      本模块定位为<b>机会监控与风险提示</b>：优先等待远月升水覆盖持有成本的无风险窗口，其次用基本面近远月强弱判断正套/反套方向；不将跨月价差纳入策略组合。
    </div>`;

  /* ---------- 全期限无风险窗口扫描 ---------- */
  document.getElementById('arb-scan').innerHTML = `
    <thead><tr><th>合约对（近 / 远）</th><th>当前价差</th><th>年化升水</th><th>理论持有成本</th><th>距无风险窗口</th><th>z-score</th><th>20日均量</th><th>状态</th></tr></thead>
    <tbody>${cal.pairs.map(r => `<tr>
      <td class="name">${r.near} / ${r.far}<small>${fmt(r.near_price)} / ${fmt(r.far_price)} 元/吨</small></td>
      <td class="${clsNum(r.spread)}">${signed(r.spread, 0)}</td>
      <td>${fmt(r.carry_annual, 2)}%</td>
      <td>${fmt(r.carry_cost_points, 1)}</td>
      <td class="${r.arb_window ? 'good' : ''}">${r.arb_window ? '已覆盖 ' + fmt(-r.arb_gap_points, 1) : fmt(r.arb_gap_points, 1)}</td>
      <td>${fmt(r.z, 2)}</td>
      <td>${fmt(r.liquidity)}</td>
      <td>${r.arb_window ? '<span class="tag bull">窗口开启</span>' : '<span class="tag neutral">未开启</span>'}</td>
    </tr>`).join('')}</tbody>`;
}

function initCalendar() {
  document.querySelectorAll('#cal-tabs button').forEach(b => {
    b.addEventListener('click', () => switchCalendar(b.dataset.p));
  });
  renderCalendar('SS');
}
