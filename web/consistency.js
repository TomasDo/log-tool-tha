// Hip marker coordinates are compared as recorded. No fitting between rounds.
function createHipReview(jump) {
  const get = id => document.getElementById(id);
  const dialog = get("hip-review"), report = get("hc-report");
  const plan = get("hc-plan"), mode = get("hc-mode"), open = get("hip-check");
  const buttonLabel = open.textContent;
  const colors = ["#5cbcff", "#ffae63", "#55dabc", "#d79cff", "#fa8295", "#d6dd7c"];
  const color = n => colors[(n - 1) % colors.length];
  const mm = (v, digits = 2) => v == null ? "—" : v.toFixed(digits);
  const pointId = (kind, i) => kind === "sparse" ? "S" + (i + 1) : "D" + String(i + 1).padStart(2, "0");
  const roundName = n => "第 " + n + " 轮";
  let groups = [], labels = new Map(), date = "", dispose = null;

  function el(tag, cls, ...content) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    node.append(...content);
    return node;
  }
  const p = (...text) => el("p", "", ...text);
  const hint = (...text) => el("p", "hc-hint", ...text);
  function button(text, click, cls = "") {
    const b = el("button", cls, text);
    b.type = "button";
    b.addEventListener("click", click);
    return b;
  }
  function line(n) {
    return button("行 " + n, () => { dialog.close(); jump(n); }, "hc-line");
  }
  function badge(n) {
    const b = el("span", "hc-round", roundName(n));
    b.style.setProperty("--dot", color(n));
    return b;
  }
  function table(headings, rows) {
    const row = (tag, cells) => el("tr", "", ...cells.map(v => el(tag, "", v)));
    return el("div", "hc-table", el("table", "",
      el("thead", "", row("th", headings)),
      el("tbody", "", ...rows.map(cells => row("td", cells)))));
  }
  function section(title, ...children) {
    return el("section", "hc-section", el("h3", "", title), ...children);
  }
  function label(g) {
    const first = g.rounds[0];
    return [labels.get(g.uuid) || "方案未确认", first?.time || g.time, g.rounds.length + " 轮",
      "行 " + (first?.start || g.start)].join(" · ");
  }
  function score(g) {
    return Math.max(...[g.first, g.last].map(v => !v || v.reason ? 0 : v.sets.length));
  }
  function reset() {
    if (dialog.open) dialog.close();
    groups = [];
    open.textContent = buttonLabel;
    open.disabled = true;
    report.replaceChildren();
    plan.replaceChildren();
  }
  function load(data) {
    const previous = groups[plan.value]?.start;
    groups = data.hip_consistency || [];
    labels = new Map(data.summaries.map(s => [s.uuid, s.label]));
    date = data.date_source === "filename" ? data.date : "";
    const count = groups.filter(g => score(g)).length;
    open.textContent = buttonLabel + (count ? " · " + count + " 组可比" : "");
    open.disabled = data.file_quality?.analyzable === false;
    plan.replaceChildren(...groups.map((g, i) => new Option(label(g), i)));
    const i = groups.findIndex(g => g.start === previous);
    if (i < 0) {
      const best = groups.reduce((a, g) => !a || score(g) > score(a) ? g : a, null);
      plan.selectedIndex = groups.indexOf(best);
      mode.value = preferredMode(best);
    } else plan.selectedIndex = i;
  }
  function preferredMode(group) {
    return group?.first.reason && group.last && !group.last.reason ? "last" : "first";
  }
  function show(index) {
    if (index !== undefined && index !== plan.selectedIndex) {
      plan.selectedIndex = index;
      mode.value = preferredMode(groups[index]);
    }
    dialog.showModal();
    render();
  }
  function addShortcut(card, uuid) {
    const choices = groups.filter(g => g.uuid === uuid);
    if (!choices.length) return;
    const best = choices.sort((a, b) => score(b) - score(a))[0];
    card.append(button(buttonLabel + " · " + best.rounds.length + " 轮", ev => {
      ev.stopPropagation();
      show(groups.indexOf(best));
    }, "hc-shortcut"));
  }
  function nearestExample(data) {
    let best;
    for (const {a, b, ab, ba} of data.pairs) {
      for (const [n, other, list] of [[a, b, ab], [b, a, ba]]) {
        list.forEach(({mm, index}, i) => {
          if (!best || mm > best.mm) best = {n, other, i, index, mm};
        });
      }
    }
    return best;
  }
  function conclusion(data, focus) {
    const box = el("section", "hc-conclusion", el("h3", "", "结论"));
    const {sets, pairs, reason} = data;
    const add = (title, ...text) => box.append(el("h4", "", title), ...text);
    if (reason) {
      add("现有记录不足以判断多轮点位是否一致", p(reason));
    } else {
      const counts = sets.map(s => s.dense.length);
      const equalCounts = counts.every(n => n === counts[0]);
      const exact = equalCounts && sets.every(s => sameCoordinates(sets[0], s));
      const apart = focus.mm > 5;
      const title = apart ? "日志不支持“各轮采集点位均一致”的说法"
        : exact ? "各轮记录的密集点位置完全重合"
        : !equalCounts ? "各轮记录的密集点数量不同，不能逐点对应"
        : "各轮密集点未完全重合，差异见下方距离";
      add(title);
      box.append(p("髋骨会随体位变化而移动。只要阵列与髋骨保持固定，比较针尖相对阵列的位置，就能扣除髋骨整体的平移和转动。"));
      const last = sets.at(-1).n;
      if (apart) {
        box.append(p("不计采集顺序，在" + roundName(last) + "中为之前的每个精注册点找最近的点，允许重复匹配。"));
        for (const t of pairs.filter(t => t.b === last)) {
          const missed = t.ab.filter(d => d.mm > 5).length;
          const strip = el("div", "hc-strip");
          for (const d of t.ab) strip.append(el("i", d.mm > 5 ? "far" : ""));
          box.append(el("div", "hc-distance", badge(t.a), strip,
            el("span", "", t.ab.length + " 个点中有 ", el("strong", "", missed + " 个"), "相距超过 5 毫米")));
        }
        box.append(hint("每个标记代表一个密集点。橙色表示在" + roundName(last) + "找不到 5 毫米以内的点。5 毫米仅用于展示差异。"));
      }
      if (focus.mm > 0) {
        const a = sets.find(s => s.n === focus.n).dense[focus.i];
        const b = sets.find(s => s.n === focus.other).dense[focus.index];
        const dist = focus.mm > 0 && focus.mm < .005 ? "小于 0.005" : mm(focus.mm);
        box.append(p("最大的一处差异在" + roundName(focus.n) + " " + pointId("dense", focus.i) + "（", line(a.line),
          "）。" + roundName(focus.other) + "离它最近的点是 " + pointId("dense", focus.index) + "（", line(b.line),
          "），两点相距 ", el("strong", "", dist + " 毫米"), "。"));
      } else if (exact) {
        box.append(p("忽略采集顺序后，每轮的 " + counts[0] + " 个密集点都能与其他轮的点一一重合。"));
      } else {
        box.append(p("各轮覆盖的位置相同，但部分位置的重复采集次数不同。"));
      }
      const spans = sets.filter(s => s.span_mm != null).sort((a, b) => b.span_mm - a.span_mm);
      const high = spans[0], low = spans.at(-1);
      if (spans.length > 1 && high.span_mm - low.span_mm >= .01) {
        box.append(p("每轮取相隔最远的两个密集点，" + roundName(high.n) + "相距 " + mm(high.span_mm)
          + " 毫米，" + roundName(low.n) + "相距 " + mm(low.span_mm) + " 毫米，相差 "
          + mm(high.span_mm - low.span_mm) + " 毫米。单纯改变采集顺序或整体移动不会改变这个距离。"));
      }
      if (!apart && !exact && focus.mm > 0) box.append(p("逐点查找最近点时，所有距离均在 5 毫米以内。同一个点可能被多次选中，请结合一对一配对数阅读。"));
      let rough;
      for (const t of pairs) t.sparse_mm.forEach((d, i) => {
        if (d != null && (!rough || d > rough.d)) rough = {d, i, a: t.a, b: t.b};
      });
      if (rough?.d >= .01) box.append(p("粗注册点按采集顺序对照，" + roundName(rough.a) + "与" + roundName(rough.b)
        + "的第 " + (rough.i + 1) + " 个点相差 " + mm(rough.d) + " 毫米。"));
      box.append(hint("探针验证看针尖位置测得准不准，重复采点看针尖每次是否放在同一处。以上距离以髋骨阵列为参照，不能据此判断操作对错、阵列是否松动或注册误差变化的原因。"));
    }
    for (const issue of data.excluded) box.append(p(roundName(issue.n) + "未纳入比较，" + issue.reason + "。"));
    return box;
  }
  function sameCoordinates(a, b) {
    const keys = s => s.dense.map(p => p.xyz.join(",")).sort();
    const left = keys(a);
    return keys(b).every((key, i) => key === left[i]);
  }
  function history(g, data) {
    const sets = new Map(data.sets.map(s => [s.n, s]));
    const rows = g.rounds.flatMap(r => r.calculations.map((c, i, list) => {
      const chosen = mode.value === "first" ? i === 0 : i === list.length - 1;
      return [badge(r.n), i ? "重算 " + i : "首次", c.time, c.sparse, c.dense,
        mm(c.error_mm, 3), chosen ? mm(sets.get(r.n)?.span_mm) : "—",
        chosen && sets.has(r.n) ? el("b", "hc-current", "选用") : "—", line(c.line)];
    }));
    const block = section("注册记录", hint("稀疏点用于粗注册，密集点用于精注册。同轮追加采点后重算仍归入原轮。解锁只清粗点时保留密集点。普通粗点撤销和部分密集点撤销没有每日日志，点数仅代表可见记录，无法确认算法最终采用了哪些点。"));
    if (rows.length) block.append(table(["轮次", "计算", "时间", "稀疏点", "密集点", "注册误差 (mm)", "最大跨度 (mm)", "比较范围", "原文"], rows));
    if (g.notes.length) {
      const d = el("details", "hc-notes", el("summary", "", "分轮依据与未纳入记录 · " + g.notes.length + " 条"));
      d.open = !!data.reason || g.notes.some(n => !n.text.startsWith("清空"));
      for (const note of g.notes) d.append(p(line(note.line), "　" + note.text));
      block.append(d);
    }
    return block;
  }
  function comparisons(data) {
    const block = section("密集点对比",
      hint("分别从两轮中逐点寻找对方最近的点，合并两个方向的距离取中位数。右侧配对数要求每个点最多使用一次，允许打乱顺序。1、2、5 毫米仅用来展示距离，与临床合格标准无关。"),
      table(["轮次", "点数", "最近距离中位数", "最大最近距离", "≤ 1 mm 配对", "≤ 2 mm 配对", "≤ 5 mm 配对"],
        data.pairs.map(t => [t.a + " ↔ " + t.b, t.ab.length + " / " + t.ba.length,
          mm(t.median_mm) + " mm", mm(t.max_mm) + " mm", ...[1, 2, 5].map(n => t.matches[n] + " 对")])));
    if (data.triples_within_2 != null) {
      block.append(hint("从三轮各取一个密集点，三点两两相距都不超过 2 毫米的组合有 " + data.triples_within_2 + " 组。不同组合可共用采集点。"));
    }
    return block;
  }
  function sparse(data) {
    const count = Math.max(...data.sets.map(s => s.sparse.length));
    if (!count) return hint("未记录稀疏点，当前仅比较密集点。");
    const ids = Array.from({length: count}, (_, i) => i);
    const block = section("稀疏点对比", hint("按采集顺序比较同序号点，单位为毫米。若采集顺序改变，不能默认同序号代表同一解剖位置。沿用的点或缺失的点以横线表示。"),
      table(["轮次", ...ids.map(i => pointId("sparse", i))],
        data.pairs.map(t => [t.a + " ↔ " + t.b, ...ids.map(i => mm(t.sparse_mm[i]))])));
    if (count >= 3) block.append(hint("前三个稀疏点组成的三角形边长（毫米）"),
      table(["轮次", "S1 – S2", "S1 – S3", "S2 – S3"],
        data.sets.map(s => [badge(s.n), ...[0, 1, 2].map(i => mm(s.sides_mm[i]))])));
    return block;
  }
  function checks(g, data) {
    const all = data.sets.flatMap(s => s.sparse.concat(s.dense));
    const points = [...new Map(all.map(p => [p.line, p])).values()];
    const valid = points.filter(p => p.closure_mm != null);
    const block = section("髋骨移动对比较的影响");
    const ex = data.ndi_example;
    if (ex) {
      block.append(p("以可反算的最近点对中距离最短的一对为例，" + roundName(ex.a) + " " + pointId("dense", ex.i) + "（", line(ex.line),
        "）和" + roundName(ex.b) + " " + pointId("dense", ex.j) + "（", line(ex.other_line),
        "）。两次采点时，阵列在 NDI 中的位置相差 " + mm(ex.marker_mm) + " mm、姿态相差 " + mm(ex.angle_deg)
        + "°。针尖在 NDI 中相距 " + mm(ex.probe_mm) + " mm，",
        el("strong", "", "换到各自当时的髋骨阵列坐标系后相距 " + mm(ex.hip_mm) + " mm"), "。"));
    }
    if (points.length) {
      const worst = valid.reduce((a, p) => !a || p.closure_mm > a.closure_mm ? p : a, null);
      const result = p("所选 " + points.length + " 条采点记录中，有 " + valid.length + " 条可用 NDI 数据反算。");
      if (worst) result.append("反算位置与髋骨阵列坐标的最大差值为 " + mm(worst.closure_mm, 6) + " mm（", line(worst.line), "）。");
      if (points.length > valid.length) result.append("缺少配套数据的点仅按直接记录的坐标比较。");
      block.append(result);
    }
    if (g.probe) block.append(p("采点前最近一次探针标定误差为 " + mm(g.probe.error_mm, 6) + " mm（", line(g.probe.line), "）。标定误差与术中探针验证误差需分开看。"));
    block.append(hint("点距直接使用日志中的髋骨阵列坐标。反算为每个点单独使用采集当时的探针位置和阵列位姿（四元数 w、x、y、z）。若阵列相对骨骼发生位移，单靠这些记录无法确定真实骨面落点。注册误差也不能代替点位差异。"));
    return block;
  }
  function cloud(data, focus) {
    const points = [];
    const refs = new Map();
    for (const s of data.sets) {
      for (const kind of ["dense", "sparse"]) {
        s[kind].forEach((p, i) => {
          const pt = {...p, n: s.n, kind, i, id: pointId(kind, i), idx: points.length,
            motion: kind === "dense" ? s.motion[i] : null};
          refs.set([s.n, kind, i].join(), pt);
          points.push(pt);
        });
      }
    }
    const find = (n, kind, i) => refs.get([n, kind, i].join());
    function counterparts(pt) {
      const results = [];
      for (const t of data.pairs) {
        if (pt.n !== t.a && pt.n !== t.b) continue;
        const other = pt.n === t.a ? t.b : t.a;
        const match = pt.kind === "dense" ? (pt.n === t.a ? t.ab : t.ba)[pt.i]
          : {index: pt.i, mm: t.sparse_mm[pt.i]};
        results.push(match.mm == null ? null : {pt: find(other, pt.kind, match.index), mm: match.mm});
      }
      return results;
    }
    let selected = focus ? find(focus.n, "dense", focus.i) : points[0];
    let matches = [], hits = [], drag = null, yaw = -.48, pitch = -.45, zoom = 1;
    const hidden = new Set();
    const canvas = el("canvas");
    canvas.setAttribute("aria-label", "髋骨阵列坐标系三维点图，可拖动旋转，也可用右侧列表选点");
    const detail = el("div", "hc-point");
    const selector = el("select");
    selector.setAttribute("aria-label", "选择采集点");
    const pointLabel = pt => roundName(pt.n) + "  " + pt.id;
    for (const pt of points) selector.add(new Option(pointLabel(pt), pt.idx));
    selector.onchange = () => choose(points[selector.value]);
    const toggles = el("div", "hc-toggles");
    const legend = new Map();
    for (const {n} of data.sets) {
      const check = el("input");
      check.type = "checkbox";
      check.checked = true;
      legend.set(n, check);
      check.onchange = () => {
        if (check.checked) hidden.delete(n);
        else if (hidden.size < data.sets.length - 1) hidden.add(n);
        else check.checked = true;
        if (hidden.has(selected.n)) choose(points.find(pt => !hidden.has(pt.n)));
        else draw();
      };
      toggles.append(el("label", "", check, badge(n)));
    }
    const ctr = [0, 1, 2].map(k => {
      const values = points.map(pt => pt.xyz[k]);
      return (Math.max(...values) + Math.min(...values)) / 2;
    });
    for (const pt of points) pt.centered = pt.xyz.map((v, k) => v - ctr[k]);
    const radius = Math.max(1, ...points.map(pt => Math.hypot(...pt.centered)));
    const controls = el("div", "hc-views");
    for (const [name, a, b] of [["XY", 0, 0], ["XZ", 0, Math.PI/2], ["YZ", -Math.PI/2, 0], ["复位", -.48, -.45]]) {
      controls.append(button(name, () => { yaw = a; pitch = b; zoom = 1; draw(); }));
    }
    const plot = el("div", "hc-plot", canvas, controls);
    const block = section("采集点分布",
      el("div", "hc-legend", toggles, hint("● 密集点　◆ 稀疏点　虚线连接所选点与其他轮对应点")),
      el("div", "hc-grid", plot, el("aside", "", selector, detail)),
      hint("拖动旋转，滚轮缩放，点击点位查看原文。勾选轮次只影响图中显示，距离按三维坐标计算。"));
    const list = el("details", "hc-notes hc-points", el("summary", "", "查看逐点明细 · 展开后可一并打印"));
    list.ontoggle = () => {
      if (!list.open || list.childElementCount > 1) return;
      list.append(hint("坐标和距离均为毫米。S 点对照相同序号，D 点显示其他轮最近点的编号和距离。点击点号可在图上定位。"));
      for (const s of data.sets) {
        const others = data.sets.filter(v => v.n !== s.n);
        const locate = pt => button(pt.id, () => {
          choose(pt);
          plot.scrollIntoView({block: "center"});
        }, "hc-link");
        const rows = points.filter(pt => pt.n === s.n).sort((a, b) => a.line - b.line).map(pt => [
          locate(pt), pt.time, ...pt.xyz.map(v => mm(v)), ...counterparts(pt).map(q =>
            q ? el("span", "", locate(q.pt), "　" + mm(q.mm)) : "—"), line(pt.line)]);
        list.append(el("div", "hc-detail-round", el("h3", "", badge(s.n)),
          table(["点号", "时间", "X", "Y", "Z", ...others.map(v => "对照" + roundName(v.n)), "原文"], rows)));
      }
    };
    function choose(pt) {
      selected = pt;
      selector.value = pt.idx;
      legend.get(pt.n).checked = true;
      hidden.delete(pt.n);
      const xyz = pt.xyz.map(v => mm(v)).join("  /  ");
      detail.replaceChildren(el("div", "hc-time", pt.time, "　", line(pt.line)),
        hint("髋骨阵列坐标 X / Y / Z（mm）"), el("b", "hc-xyz", xyz));
      matches = [];
      const rows = [];
      for (const match of counterparts(pt)) {
        if (!match) continue;
        const q = match.pt;
        matches.push(q);
        rows.push(el("div", "hc-pair", button(pointLabel(q), () => choose(q), "hc-link"),
          el("b", "", mm(match.mm) + " mm"), line(q.line)));
      }
      if (rows.length) detail.append(hint(pt.kind === "dense" ? "其他轮最近的密集点" : "其他轮同序号的稀疏点"), ...rows);
      if (pt.closure_mm != null) {
        detail.append(hint("NDI 反算差值 " + mm(pt.closure_mm, 6) + " mm"),
          el("div", "hc-ndi", "探针 ", line(pt.probe_line), "　阵列 ", line(pt.marker_line)));
      } else detail.append(hint("NDI 记录不全或无效，未反算此点。"));
      const m = pt.motion;
      if (m) {
        const prev = find(pt.n, pt.kind, pt.i - 1);
        detail.append(hint("从 ", button(prev.id, () => choose(prev), "hc-link"),
          " 到 " + pt.id + "，针尖相对髋骨阵列移动 " + mm(m.hip_mm) + " mm。"));
        if (m.probe_mm != null) detail.append(hint("同期在 NDI 坐标中，针尖移动 " + mm(m.probe_mm)
          + " mm，阵列原点移动 " + mm(m.marker_mm) + " mm，阵列转动 " + mm(m.angle_deg, 3) + "°。"));
      }
      draw();
    }
    function draw() {
      const w = canvas.clientWidth, h = canvas.clientHeight;
      if (!w || !h) return;
      const dpr = window.devicePixelRatio || 1;
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
      const ctx = canvas.getContext("2d");
      ctx.scale(dpr, dpr);
      const ca = Math.cos(yaw), sa = Math.sin(yaw), cb = Math.cos(pitch), sb = Math.sin(pitch);
      const scale = (Math.min(w, h) - 44) / (radius * 2) * zoom;
      function rotate([x, y, z]) {
        const u = x * ca - z * sa, v = x * sa + z * ca;
        return [u, y * cb - v * sb, y * sb + v * cb];
      }
      function project(pt) {
        const [x, y, z] = rotate(pt.centered);
        return {x: w/2 + x * scale, y: h/2 - y * scale, z, pt};
      }
      function stroke(a, b, ink) {
        ctx.strokeStyle = ink;
        ctx.beginPath();
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(b.x, b.y);
        ctx.stroke();
      }
      hits = points.filter(pt => !hidden.has(pt.n)).map(project).sort((a, b) => a.z - b.z);
      const origin = project(selected);
      ctx.setLineDash([4, 4]);
      for (const q of matches) if (!hidden.has(q.n)) stroke(origin, project(q), "#d1e1f2");
      ctx.setLineDash([]);
      const dot = ({pt, x, y}, highlight) => {
        const r = pt.kind === "dense" ? 4 : 6;
        ctx.fillStyle = color(pt.n);
        ctx.strokeStyle = highlight ? "#ffffff" : "#0a1826";
        ctx.lineWidth = highlight ? 1.6 : 1;
        ctx.beginPath();
        if (pt.kind === "dense") ctx.arc(x, y, r, 0, 2 * Math.PI);
        else { ctx.moveTo(x, y-r); ctx.lineTo(x+r, y); ctx.lineTo(x, y+r); ctx.lineTo(x-r, y); ctx.closePath(); }
        ctx.fill();
        ctx.stroke();
      };
      hits.forEach(hit => dot(hit, false));
      for (const q of matches) if (!hidden.has(q.n)) dot(project(q), true);
      dot(origin, true);
      ctx.beginPath();
      ctx.arc(origin.x, origin.y, 10, 0, 2 * Math.PI);
      ctx.stroke();
      ctx.fillStyle = "#f2f7fd";
      ctx.font = "bold 12px system-ui";
      ctx.fillText(selected.id, origin.x + (origin.x > w - 50 ? -40 : 13), origin.y + 4);
      ctx.lineWidth = 1.2;
      ctx.font = "11px system-ui";
      const center = {x: 42, y: h-42};
      ["X", "Y", "Z"].forEach((axis, i) => {
        const [u, v] = rotate([0, 1, 2].map(j => i === j ? 1 : 0));
        if (Math.hypot(u, v) < .15) return;
        stroke(center, {x: center.x + u*25, y: center.y - v*25}, "#9ab0c6");
        ctx.fillText(axis, center.x + u*34-3, center.y - v*34+4);
      });
      const bar = 10 ** Math.floor(Math.log10(100 / scale));
      stroke({x: w-20, y: h-19}, {x: w-20-bar*scale, y: h-19}, "#9ab0c6");
      ctx.textAlign = "right";
      ctx.fillText(Number(bar.toPrecision(2)) + " mm", w-20, h-25);
    }
    canvas.onpointerdown = e => {
      canvas.setPointerCapture(e.pointerId);
      drag = {x: e.clientX, y: e.clientY, yaw, pitch, moved: false};
    };
    canvas.onpointermove = e => {
      if (!drag) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      if (Math.hypot(dx, dy) > 3) drag.moved = true;
      if (!drag.moved) return;
      yaw = drag.yaw - dx / 135;
      pitch = drag.pitch + dy / 135;
      draw();
    };
    canvas.onpointerup = e => {
      if (drag && !drag.moved) {
        const box = canvas.getBoundingClientRect();
        let best, radius = 13;
        for (const {x, y, pt} of hits) {
          const d = Math.hypot(e.clientX - box.left - x, e.clientY - box.top - y);
          if (d <= radius) { best = pt; radius = d; }
        }
        if (best) choose(best);
      }
      drag = null;
    };
    canvas.onlostpointercapture = () => { drag = null; };
    canvas.addEventListener("wheel", e => {
      e.preventDefault();
      zoom = Math.max(.5, Math.min(6, zoom * Math.exp(-e.deltaY / 600)));
      draw();
    }, {passive: false});
    const observer = new ResizeObserver(draw);
    observer.observe(canvas);
    dispose = () => observer.disconnect();
    choose(selected);
    return {block, list};
  }

  function render() {
    dispose?.();
    dispose = null;
    const g = groups[plan.value];
    report.replaceChildren();
    report.scrollTop = 0;
    plan.hidden = !g;
    mode.hidden = !g?.last;
    get("hc-print").hidden = !g;
    if (!g) {
      report.append(section("结论", p("本文件未找到可供比较的髋骨注册采集记录。请核对原文中是否有髋配准步骤、阵列坐标和计算结果。")));
      return;
    }
    if (!g.last) mode.value = "first";
    const data = g[mode.value];
    const focus = nearestExample(data);
    report.append(el("div", "hc-meta", [date, label(g), mode.selectedOptions[0].text].filter(Boolean).join("　/　")),
      conclusion(data, focus), history(g, data));
    if (data.pairs.length) report.append(comparisons(data));
    const plot = data.pairs.length || data.sets.length === 1 ? cloud(data, focus) : null;
    if (plot) report.append(plot.block);
    if (data.pairs.length) report.append(sparse(data));
    report.append(checks(g, data));
    if (plot) report.append(plot.list);
  }
  open.onclick = () => show();
  plan.onchange = () => { mode.value = preferredMode(groups[plan.value]); render(); };
  mode.onchange = render;
  get("hc-close").onclick = () => dialog.close();
  get("hc-print").onclick = () => window.print();
  dialog.addEventListener("close", () => {
    dispose?.();
    dispose = null;
  });
  return {reset, load, addShortcut};
}
