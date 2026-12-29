(function () {
  const DATA = window.CHAIN_DATA;
  const NODES = DATA.nodes;
  const NODE_MAP = new Map(NODES.map((n) => [n.id, n]));
  const SERIES = DATA.series;
  const LINKS = DATA.links;
  const STAGE_NAMES = { 1: "资源端", 2: "冶炼 / 中间品", 3: "材料加工", 4: "终端需求" };
  const PALETTE = ["#B46232", "#1E5B54", "#3D6E8C", "#6B7A3A"];
  const state = { activeNode: null, filterStage: "all", query: "", range: "all", chart: null };

  const $ = (sel, root) => (root || document).querySelector(sel);
  const fmt = (v, digits) => {
    if (v === null || v === undefined || isNaN(v)) return "—";
    return Number(v).toLocaleString("zh-CN", { minimumFractionDigits: digits || 0, maximumFractionDigits: digits || 0 });
  };
  const changeClass = (v) => (v > 0 ? "up" : v < 0 ? "down" : "flat");
  const changeText = (v, pct) => {
    if (v === null || v === undefined || isNaN(v)) return "—";
    const sign = v > 0 ? "+" : "";
    const val = Math.abs(v) >= 100 ? fmt(v, 0) : fmt(v, 1);
    const p = pct === null || pct === undefined || isNaN(pct) ? "" : `（${sign}${pct.toFixed(1)}%）`;
    return `${sign}${val}${p}`;
  };

  function primaryInfo(node) {
    const first = node.series[0];
    const s = SERIES[first[0]];
    if (!s || !s.points.length) return null;
    if (node.override) {
      return { override: true, val: node.override[0], unit: node.override[1], note: node.override[2], date: "最新公开报价", chg: null, pct: null, series: s };
    }
    const pts = s.points;
    const last = pts[pts.length - 1];
    const prev = pts.length > 1 ? pts[pts.length - 2] : null;
    const chg = prev ? last[1] - prev[1] : null;
    const pct = prev && prev[1] ? (chg / prev[1]) * 100 : null;
    return { override: false, val: last[1], unit: s.unit, date: last[0], chg, pct, series: s };
  }

  function sparkline(points, color, width, height) {
    const w = width || 74, h = height || 26, pad = 2;
    const arr = points.slice(-24).map((p) => p[1]);
    if (arr.length < 2) return "";
    const min = Math.min(...arr), max = Math.max(...arr), span = max - min || 1;
    const coords = arr.map((v, i) => {
      const x = pad + (i / (arr.length - 1)) * (w - pad * 2);
      const y = pad + (1 - (v - min) / span) * (h - pad * 2);
      return [x.toFixed(1), y.toFixed(1)];
    });
    const line = coords.map((c) => c.join(",")).join(" ");
    const area = `${pad},${h} ${line} ${w - pad},${h}`;
    const gid = "sg" + Math.random().toString(36).slice(2, 8);
    return `<svg class="spark" viewBox="0 0 ${w} ${h}" aria-hidden="true">
      <defs><linearGradient id="${gid}" x1="0" x2="0" y1="0" y2="1">
        <stop offset="0" stop-color="${color}" stop-opacity=".20"/><stop offset="1" stop-color="${color}" stop-opacity="0"/>
      </linearGradient></defs>
      <polygon points="${area}" fill="url(#${gid})"/>
      <polyline points="${line}" fill="none" stroke="${color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>
      <circle cx="${coords[coords.length - 1][0]}" cy="${coords[coords.length - 1][1]}" r="2.1" fill="${color}" stroke="#fff" stroke-width="1"/>
    </svg>`;
  }

  function renderCards() {
    const containers = { 1: $("#nodes-stage1"), 2: $("#nodes-stage2"), 3: $("#nodes-stage3"), 4: $("#nodes-stage4") };
    NODES.forEach((node, idx) => {
      const info = primaryInfo(node);
      const isDemand = !!node.demand;
      let valHtml = "—", chgClass = "flat", chgTxt = "暂无数据";
      if (info) {
        if (info.override) {
          valHtml = `${fmt(info.val, info.val < 100 ? 1 : 0)}<small>${info.unit}</small>`;
          chgTxt = info.note || "最新公开报价";
        } else {
          valHtml = `${fmt(info.val, info.val < 100 || isDemand ? 1 : 0)}<small>${info.unit}</small>`;
          chgClass = changeClass(info.chg);
          chgTxt = changeText(info.chg, info.pct);
        }
      }
      const spark = info && info.series ? sparkline(info.series.points, node.color) : "";
      const proxyTag = node.proxy ? `<span class="pill proxy" title="该产品无公开长周期报价，展示代理/成本锚">代理</span>` : "";
      const auxTag = node.aux ? `<span class="pill">辅料</span>` : "";
      const el = document.createElement("article");
      el.className = "node" + (node.aux ? " aux" : "");
      el.dataset.id = node.id;
      el.style.setProperty("--c", node.color);
      el.style.animationDelay = `${Math.min(idx * 28, 420)}ms`;
      el.innerHTML = `
        <svg class="node-arrow" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M7 17L17 7M9 7h8v8"/></svg>
        <div class="node-top">
          <div class="node-icon">${node.icon}</div>
          <div class="node-title">
            <h3>${node.name}${proxyTag}${auxTag}</h3>
            <div class="alias">${node.alias}</div>
          </div>
        </div>
        <div class="node-tag"><b>${node.tag}</b> · ${node.sub}</div>
        <div class="node-bottom">
          <div class="node-price">
            <span class="val">${valHtml}</span>
            <span class="chg ${chgClass}">${chgTxt}</span>
          </div>
          ${spark}
        </div>`;
      el.addEventListener("click", () => openNode(node.id));
      el.addEventListener("mouseenter", () => highlightLinks(node.id));
      el.addEventListener("mouseleave", () => highlightLinks(state.activeNode));
      containers[node.stage].appendChild(el);
    });
  }

  function drawLinks() {
    const map = $("#chainMap");
    const svg = $("#linkLayer");
    const mr = map.getBoundingClientRect();
    svg.setAttribute("viewBox", `0 0 ${map.scrollWidth} ${map.scrollHeight}`);
    svg.style.width = map.scrollWidth + "px";
    svg.style.height = map.scrollHeight + "px";
    let defs = `<defs>
      <marker id="arrowBase" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
        <path d="M1,1.5 L8.5,5 L1,8.5 z" fill="#C8BFB0"/></marker>
      <marker id="arrowActive" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
        <path d="M1,1.5 L8.5,5 L1,8.5 z" fill="#B46232"/></marker>
    </defs>`;
    let paths = "";
    LINKS.forEach((ln, i) => {
      const a = map.querySelector(`.node[data-id="${ln[0]}"]`);
      const b = map.querySelector(`.node[data-id="${ln[1]}"]`);
      if (!a || !b) return;
      const ar = a.getBoundingClientRect(), br = b.getBoundingClientRect();
      const y1 = ar.top - mr.top + ar.height / 2;
      const y2 = br.top - mr.top + br.height / 2;
      const x1 = ar.right - mr.left;
      const x2 = br.left - mr.left;
      let d;
      if (x2 > x1 + 20) {
        const gap = x2 - x1;
        const c1 = x1 + Math.max(22, gap * 0.45), c2 = x2 - Math.max(22, gap * 0.45);
        d = `M ${x1} ${y1} C ${c1} ${y1}, ${c2} ${y2}, ${x2 - 2} ${y2}`;
      } else {
        const bulge = 44 + Math.min(30, Math.abs(y2 - y1) * 0.08);
        d = `M ${x1} ${y1} C ${x1 + bulge} ${y1}, ${x2 + bulge} ${y2}, ${x2 + 1} ${y2}`;
      }
      const dashed = ln[3] === "aux" ? ' stroke-dasharray="4 4"' : "";
      const width = ln[3] === "main" ? 1.9 : 1.4;
      const color = (NODE_MAP.get(ln[0]) || {}).color || "#B46232";
      paths += `<circle cx="${x1}" cy="${y1}" r="2.4" fill="${color}" opacity=".55"/>`;
      paths += `<path data-i="${i}" data-from="${ln[0]}" data-to="${ln[1]}" data-color="${color}" data-main="${ln[3] === "main" ? "1" : "0"}" d="${d}" stroke="#C3B8A5" stroke-width="${width}" opacity=".72"${dashed} marker-end="url(#arrowBase)"><title>${ln[2]}</title></path>`;
    });
    svg.innerHTML = defs + paths;
    highlightLinks(state.activeNode);
  }

  function highlightLinks(nodeId) {
    const svg = $("#linkLayer");
    svg.querySelectorAll("path").forEach((p) => {
      const related = nodeId && (p.dataset.from === nodeId || p.dataset.to === nodeId);
      const dimByFilter = p.dataset.from && p.dataset.to ? (isNodeDimmed(p.dataset.from) || isNodeDimmed(p.dataset.to)) : false;
      if (dimByFilter) {
        p.setAttribute("opacity", ".06");
        p.setAttribute("marker-end", "url(#arrowBase)");
        return;
      }
      if (related) {
        p.setAttribute("opacity", ".95");
        p.setAttribute("stroke", p.dataset.color);
        p.setAttribute("stroke-width", "2.3");
        p.setAttribute("marker-end", "url(#arrowActive)");
      } else {
        p.setAttribute("opacity", nodeId ? ".14" : ".72");
        p.setAttribute("stroke", "#C3B8A5");
        p.setAttribute("stroke-width", p.dataset.main === "1" ? "1.9" : "1.4");
        p.setAttribute("marker-end", "url(#arrowBase)");
      }
    });
  }

  function isNodeDimmed(id) {
    const node = NODE_MAP.get(id);
    if (!node) return true;
    if (state.filterStage !== "all" && String(node.stage) !== String(state.filterStage)) return true;
    if (state.query) {
      const hay = `${node.name} ${node.alias} ${node.tag} ${node.sub} ${(node.process || []).map((p) => p[0] + p[1]).join(" ")} ${(node.params || []).map((p) => p[0] + p[1]).join(" ")}`.toLowerCase();
      if (!hay.includes(state.query)) return true;
    }
    return false;
  }

  function applyFilter() {
    document.querySelectorAll(".node").forEach((el) => {
      el.classList.toggle("dim", isNodeDimmed(el.dataset.id));
    });
    highlightLinks(state.activeNode);
  }

  function fillTopMeta() {
    $("#stat-nodes").textContent = NODES.length;
    $("#stat-series").textContent = Object.keys(SERIES).length;
    const starts = Object.values(SERIES).map((s) => s.start).filter(Boolean).sort();
    $("#stat-start").textContent = starts.length ? starts[0].slice(0, 7).replace("-", ".") : "—";
    $("#stat-updated").textContent = DATA.meta.updated.slice(5).replace("-", "/");
    // insight chips
    const npi = SERIES.npi_cn.points[SERIES.npi_cn.points.length - 1];
    const fecr = SERIES.fecr.points[SERIES.fecr.points.length - 1];
    const ss = SERIES.ss_spot.points[SERIES.ss_spot.points.length - 1];
    const scrapLatest = NODE_MAP.get("scrap").override || [null, "", ""];
    $("#insight-stainless").innerHTML = [
      `高镍铁 <b>${fmt(npi[1], 0)}</b> 元/镍点`,
      `高碳铬铁 <b>${fmt(fecr[1], 0)}</b> 元/50基吨`,
      `304/2B <b>${fmt(ss[1], 0)}</b> 元/吨`,
      `304废钢 <b>${fmt(scrapLatest[0], 0)}</b> 元/吨`,
    ].map((x) => `<span class="im-chip">${x}</span>`).join("");
    const ni = SERIES.ni_fut.points[SERIES.ni_fut.points.length - 1];
    $("#insight-battery").innerHTML = [
      `沪镍主力 <b>${fmt(ni[1], 0)}</b> 元/吨`,
      `硫酸镍 Ni≥<b>22.3%</b>`,
      `前驱体 Ni 5/6/8 系`,
      `正极烧结 <b>750–900°C</b>`,
    ].map((x) => `<span class="im-chip">${x}</span>`).join("");
    const direct = NODES.filter((n) => !n.proxy).length;
    const proxy = NODES.filter((n) => n.proxy).length;
    const earliest = starts[0] || "";
    $("#insight-data").innerHTML = [
      `直接价格节点 <b>${direct}</b>`,
      `代理/成本锚节点 <b>${proxy}</b>`,
      `最早序列 <b>${earliest.slice(0, 4)}</b>`,
      `序列总数 <b>${Object.keys(SERIES).length}</b>`,
    ].map((x) => `<span class="im-chip">${x}</span>`).join("");
  }

  // ---------------- Drawer ----------------
  function seriesUnionAndOption(node, range) {
    const seriesDefs = node.series.map((it, i) => {
      const s = SERIES[it[0]];
      const primary = i === 0;
      const latestDate = s.points.length ? s.points[s.points.length - 1][0] : "2026-12";
      let cutoff = null;
      if (range !== "all") {
        const years = range === "1y" ? 1 : range === "3y" ? 3 : 5;
        const [yy, mm] = latestDate.slice(0, 7).split("-").map(Number);
        cutoff = `${yy - years}-${String(mm).padStart(2, "0")}`;
      }
      const pts = cutoff ? s.points.filter((p) => p[0] >= cutoff) : s.points.slice();
      return { id: it[0], label: it[1], series: s, pts, primary };
    }).filter((x) => x.pts.length);
    const allDates = Array.from(new Set(seriesDefs.flatMap((x) => x.pts.map((p) => p[0])))).sort();
    const echartsSeries = seriesDefs.map((d, idx) => {
      const map = new Map(d.pts.map((p) => [p[0], p[1]]));
      const color = idx === 0 ? node.color : PALETTE[(idx + 1) % PALETTE.length];
      return {
        name: d.label,
        type: "line",
        data: allDates.map((date) => (map.has(date) ? map.get(date) : null)),
        smooth: 0.22,
        connectNulls: false,
        showSymbol: false,
        symbolSize: 5,
        emphasis: { focus: "series" },
        lineStyle: { width: d.primary ? 2.1 : 1.55, color },
        itemStyle: { color },
        areaStyle: d.primary
          ? {
              color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                { offset: 0, color: color + "2E" },
                { offset: 1, color: color + "00" },
              ]),
            }
          : undefined,
      };
    });
    const primaryDef = seriesDefs.find((x) => x.primary) || seriesDefs[0];
    const option = {
      animationDuration: 480,
      color: seriesDefs.map((d, i) => (i === 0 ? node.color : PALETTE[(i + 1) % PALETTE.length])),
      grid: { left: 54, right: 16, top: seriesDefs.length > 1 ? 30 : 14, bottom: 30 },
      legend: seriesDefs.length > 1
        ? { top: 0, right: 4, icon: "roundRect", itemWidth: 14, itemHeight: 3, itemGap: 12, textStyle: { fontSize: 10, color: "#5B6763" } }
        : { show: false },
      tooltip: {
        trigger: "axis",
        confine: true,
        backgroundColor: "rgba(36,48,47,.94)",
        borderWidth: 0,
        padding: [7, 10],
        textStyle: { color: "#fff", fontSize: 11 },
        axisPointer: { type: "line", lineStyle: { color: "#B9B0A0", type: "dashed" } },
        valueFormatter: (v) => (v === null || v === undefined ? "—" : fmt(v, 1) + " " + primaryDef.series.unit),
      },
      xAxis: {
        type: "category",
        boundaryGap: false,
        data: allDates,
        axisLine: { lineStyle: { color: "#DCD4C6" } },
        axisTick: { show: false },
        axisLabel: { color: "#8A928E", fontSize: 9.5, interval: Math.max(0, Math.floor(allDates.length / 5) - 1), formatter: (v) => v.replace("-", ".") },
      },
      yAxis: {
        type: "value",
        scale: true,
        splitNumber: 4,
        axisLabel: { color: "#8A928E", fontSize: 9.5, formatter: (v) => (Math.abs(v) >= 1000 ? fmt(v, 0) : fmt(v, 1)) },
        splitLine: { lineStyle: { color: "#EFEAE0" } },
      },
      series: echartsSeries,
    };
    return { option, primaryDef };
  }

  function renderStats(node, def) {
    if (!def) return "";
    const s = def.series, pts = def.pts;
    if (!pts.length) return "";
    let latest, prev, chg, pct;
    if (node.override) {
      latest = { value: node.override[0], date: node.override[2] };
      chg = null;
    } else {
      latest = pts[pts.length - 1];
      prev = pts.length > 1 ? pts[pts.length - 2] : null;
      chg = prev ? latest[1] - prev[1] : null;
      pct = prev && prev[1] ? (chg / prev[1]) * 100 : null;
    }
    const vals = pts.map((p) => p[1]);
    const avg = vals.reduce((a, b) => a + b, 0) / vals.length;
    const max = Math.max(...vals), min = Math.min(...vals);
    const unit = s.unit;
    const digit = Math.max(...vals) < 100 ? 1 : 0;
    return `
      <div class="pstat"><span>区间均值</span><b>${fmt(avg, digit)} ${unit}</b></div>
      <div class="pstat"><span>区间最高</span><b>${fmt(max, digit)} ${unit}</b></div>
      <div class="pstat"><span>区间最低</span><b>${fmt(min, digit)} ${unit}</b></div>
      <div class="pstat"><span>最新日期</span><b>${latest.date || pts[pts.length - 1][0]}</b></div>`;
  }

  function renderDrawerPriceChart(node) {
    const el = $("#priceChart");
    if (!el || !window.echarts) return;
    if (state.chart) { state.chart.dispose(); state.chart = null; }
    const { option, primaryDef } = seriesUnionAndOption(node, state.range);
    if (!primaryDef) return;
    state.chart = echarts.init(el, null, { renderer: "canvas" });
    state.chart.setOption(option);
    const statsEl = $("#priceStats");
    if (statsEl) statsEl.innerHTML = renderStats(node, primaryDef);
    const rangeText = $("#rangeLabel");
    if (rangeText) {
      const rmap = { "1y": "近 1 年", "3y": "近 3 年", "5y": "近 5 年", all: "全部历史" };
      rangeText.textContent = rmap[state.range] + (primaryDef.pts.length ? ` · ${primaryDef.pts[0][0]} 至 ${primaryDef.pts[primaryDef.pts.length - 1][0]}` : "");
    }
  }

  function openNode(id) {
    const node = NODE_MAP.get(id);
    if (!node) return;
    state.activeNode = id;
    state.range = "all";
    document.querySelectorAll(".node").forEach((el) => el.classList.toggle("active", el.dataset.id === id));
    highlightLinks(id);
    const info = primaryInfo(node);
    const stageName = STAGE_NAMES[node.stage];
    let latestBlock = "";
    if (info) {
      if (info.override) {
        latestBlock = `<div class="dr-latest">
          <span class="big">${fmt(info.val, info.val < 100 ? 1 : 0)}</span>
          <span class="unit">${info.unit}</span>
          <span class="delta flat">${info.note || "最新公开报价"}</span>
          <span class="asof">最新公开报价</span>
        </div>`;
      } else {
        latestBlock = `<div class="dr-latest">
          <span class="big">${fmt(info.val, info.val < 100 || node.demand ? 1 : 0)}</span>
          <span class="unit">${info.unit}</span>
          <span class="delta ${changeClass(info.chg)}">${changeText(info.chg, info.pct)}</span>
          <span class="asof">月度最新 · ${info.date}</span>
        </div>`;
      }
    }
    const steps = (node.process || []).map((p, i) => `
      <div class="step">
        <div class="step-no">${i + 1}</div>
        <div class="step-body"><b>${p[0]}</b><p>${p[1]}</p></div>
      </div>`).join("");
    const params = (node.params || []).map((p) => `<div class="param"><span>${p[0]}</span><b>${p[1]}</b></div>`).join("");
    const seedColors = node.series.map((it, i) => PALETTE[(i + 1) % PALETTE.length]);
    const legend = node.series.map((it, i) => `<span><i style="background:${i === 0 ? node.color : seedColors[i]}"></i>${it[1]}</span>`).join("");
    const upstream = LINKS.filter((l) => l[1] === id).map((l) => ({ id: l[0], label: NODE_MAP.get(l[0]) ? NODE_MAP.get(l[0]).name : l[0] }));
    const downstream = node.links.map((tid) => ({ id: tid, label: NODE_MAP.get(tid) ? NODE_MAP.get(tid).name : tid }));
    const relRow = (label, items) => items.length
      ? `<div class="rel-wrap"><span class="rel-label">${label}</span><div class="rel-row">${items.map((it) => `<button class="rel-chip" data-jump="${it.id}">${it.label}</button>`).join("")}</div></div>`
      : "";
    const priceSectionTitle = node.demand ? "历史产量跟踪" : "历史价格";
    const proxyHtml = node.proxy
      ? `<div class="proxy-note"><b>代理指标</b><span>该产品暂无公开长周期报价，下图以沪镍主力作为成本锚/代理指标，不代表该产品实际成交价。</span></div>`
      : "";
    const content = $("#drawerContent");
    content.innerHTML = `
      <div class="dr-hero" style="--c:${node.color}">
        <div class="dr-topline">
          <span class="dr-stage">${stageName}</span>
          <span>${node.tag}</span>
          ${node.aux ? `<span class="pill">辅料</span>` : ""}
          ${node.proxy ? `<span class="pill proxy">代理指标</span>` : ""}
        </div>
        <h2>${node.name}</h2>
        <div class="dr-alias">${node.alias}</div>
        <p class="dr-brief">${node.sub} · ${node.tag}</p>
        ${latestBlock}
      </div>

      <div class="dr-section" style="--c:${node.color}">
        <div class="dr-sec-head"><span class="bar"></span><h3>${node.demand ? "需求特征与传导" : "生产工艺"}</h3><span class="hint">${node.demand ? "终端应用" : "核心工艺路线"}</span></div>
        <div class="steps">${steps}</div>
        <div class="params">${params}</div>
      </div>

      <div class="dr-section" style="--c:${node.color}">
        <div class="dr-sec-head"><span class="bar"></span><h3>${priceSectionTitle}</h3><span class="hint" id="rangeLabel"></span></div>
        <div class="price-card">
          ${proxyHtml}
          <div class="price-head">
            <div class="range-group">
              <button class="range-btn" data-range="1y">1年</button>
              <button class="range-btn" data-range="3y">3年</button>
              <button class="range-btn" data-range="5y">5年</button>
              <button class="range-btn active" data-range="all">全部</button>
            </div>
            <div class="price-legend">${legend}</div>
          </div>
          <div id="priceChart"></div>
          <div class="price-stats" id="priceStats"></div>
        </div>
        <p class="price-note">${node.note || ""}</p>
      </div>

      <div class="dr-section" style="--c:${node.color}">
        <div class="dr-sec-head"><span class="bar"></span><h3>产业链关系</h3><span class="hint">点击可跳转</span></div>
        ${relRow("上游", upstream)}
        ${relRow("下游", downstream)}
      </div>`;

    content.querySelectorAll("[data-range]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.range = btn.dataset.range;
        content.querySelectorAll("[data-range]").forEach((b) => b.classList.toggle("active", b === btn));
        renderDrawerPriceChart(node);
      });
    });
    content.querySelectorAll("[data-jump]").forEach((btn) => {
      btn.addEventListener("click", () => openNode(btn.dataset.jump));
    });
    $("#drawerMask").classList.add("show");
    const drawer = $("#drawer");
    drawer.classList.add("open");
    drawer.setAttribute("aria-hidden", "false");
    content.scrollTop = 0;
    requestAnimationFrame(() => renderDrawerPriceChart(node));
  }

  function closeDrawer() {
    $("#drawer").classList.remove("open");
    $("#drawer").setAttribute("aria-hidden", "true");
    $("#drawerMask").classList.remove("show");
    state.activeNode = null;
    document.querySelectorAll(".node").forEach((el) => el.classList.remove("active"));
    highlightLinks(null);
    if (state.chart) { state.chart.dispose(); state.chart = null; }
  }

  function bind() {
    $("#drawerClose").addEventListener("click", closeDrawer);
    $("#drawerMask").addEventListener("click", closeDrawer);
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDrawer(); });
    document.querySelectorAll(".legend-chip").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.filterStage = btn.dataset.stage;
        document.querySelectorAll(".legend-chip").forEach((b) => b.classList.toggle("active", b === btn));
        applyFilter();
      });
    });
    const search = $("#search"), clearBtn = $("#clearSearch");
    search.addEventListener("input", () => {
      state.query = search.value.trim().toLowerCase();
      clearBtn.classList.toggle("show", state.query.length > 0);
      applyFilter();
    });
    clearBtn.addEventListener("click", () => {
      search.value = ""; state.query = ""; clearBtn.classList.remove("show"); applyFilter(); search.focus();
    });
    window.addEventListener("resize", () => {
      drawLinks();
      if (state.chart) state.chart.resize();
    });
    window.addEventListener("load", () => requestAnimationFrame(drawLinks));
  }

  renderCards();
  fillTopMeta();
  bind();
  requestAnimationFrame(() => { drawLinks(); setTimeout(drawLinks, 180); });
})();
