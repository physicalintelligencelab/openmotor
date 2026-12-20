/* Map of the studies on the home page. Positions and links come from tools/build_map.py (DATA.map), one dot per study,
   one bubble per task. After research-map by Yiqing Xu (MIT license, github.com/xuyiqing/research-map). */
(function () {
  "use strict";
  var DATA = JSON.parse(document.getElementById("catalog-data").textContent), M = DATA.map, ST = DATA.studies;
  var sec = document.getElementById("map-sec");
  if (!M || !sec) return;
  sec.hidden = false;
  var box = document.getElementById("map-box"), note = document.getElementById("map-note"), find = document.getElementById("map-q"), NS = "http://www.w3.org/2000/svg";
  var calm = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function fold(s) { return String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase(); }
  function el(tag, at, up) { var e = document.createElementNS(NS, tag); for (var k in at) e.setAttribute(k, at[k]); if (up) up.appendChild(e); return e; }
  function name(i) { return ST[i].label.replace(/ (\d{4})\b/g, " ($1)"); }
  function title(i) { return ST[i].papers.map(function (p) { return p.title; }).join("; "); }
  function count(n) { return n + (n === 1 ? " study" : " studies"); }
  var near = ST.map(function () { return []; });
  M.links.forEach(function (l) { near[l[0]].push(l[1]); near[l[1]].push(l[0]); });
  var words = ST.map(function (s) { return fold([s.label, s.lab].concat(s.papers.map(function (p) { return p.authors + " " + p.title; })).join(" ")); });
  var INTRO = "Each dot is a study and each circle a task. " + (window.matchMedia && matchMedia("(hover: none)").matches ? "Tap a dot, or the name of a task." : "Point at a dot to see the studies closest to it, or click a dot or the name of a task.");

  var view = "map", shape = "", L, svg, dots = [], at = [], top, tip, card, focus = -1, pinned = -1, hits = null, raf = 0, R = 5;

  function timeline() {  /* the same dots, stacked by year; years with few studies share the first column */
    var W = L.W, tall = shape === "tall", first = tall ? 2018 : 2014, last = 0, by = {}, r = tall ? 3.1 : 4.6, step = r * 2.35, pos = [], lab = [];
    ST.forEach(function (s) { last = Math.max(last, +s.year); });
    var n = last - first + 1, colw = W / n, per = Math.max(1, Math.floor(colw * .86 / step)), H = L.H - 34;
    var order = ST.map(function (s, i) { return i; }).sort(function (a, b) { return M.task[a] - M.task[b] || a - b; });
    order.forEach(function (i) { var c = Math.max(0, +ST[i].year - first); (by[c] = by[c] || []).push(i); });
    var most = Math.max.apply(null, Object.keys(by).map(function (c) { return Math.ceil(by[c].length / per); }));
    var up = Math.min(step, (H - 10) / most);
    for (var c = 0; c < n; c++) {
      (by[c] || []).forEach(function (i, k) { pos[i] = [c * colw + colw / 2 + (k % per - (per - 1) / 2) * step, H - r - 4 - Math.floor(k / per) * up]; });
      lab.push([c * colw + colw / 2, (c ? "" : tall ? "\u2264" : "to ") + (tall ? "'" + String(first + c).slice(2) : first + c)]);
    }
    return { pos: pos, lab: lab, r: Math.min(r, up * .44), y: H + 20 };
  }

  function draw() {
    var want = box.clientWidth < 700 ? "tall" : "wide";
    if (want === shape) return;
    shape = want; L = M[shape];
    if (svg) svg.remove();
    svg = el("svg", { viewBox: "0 0 " + L.W + " " + L.H, role: "group", "aria-label": "Map of " + ST.length + " studies in " + L.tasks.length + " tasks. The Studies page lists them all." });
    box.insertBefore(svg, box.firstChild);
    var gb = el("g", {}, svg), gh = el("g", {}, svg), gd = el("g", {}, svg), gn = el("g", {}, svg), gy = el("g", {}, svg), fs = shape === "tall" ? 12.5 : 17;
    top = el("g", { "class": "mt" }, svg);
    R = shape === "tall" ? 3.6 : 5.4;
    /* the smallest bend with which a line does not run behind a circle it has nothing to do with */
    function bend(T, a, c, x1, y1, x2, y2, u, v, g) {
      var best = 0, low = Infinity, h = Math.min(26, g * .1);
      [h, -h, g * .22, -g * .22, g * .4, -g * .4, g * .6, -g * .6].forEach(function (k, q) {
        var mx = (x1 + x2) / 2 - v * k, my = (y1 + y2) / 2 + u * k, bad = q * .5;
        for (var i = 1; i < 24; i++) {
          var t = i / 24, x = (1 - t) * (1 - t) * x1 + 2 * t * (1 - t) * mx + t * t * x2, y = (1 - t) * (1 - t) * y1 + 2 * t * (1 - t) * my + t * t * y2;
          if (x < 4 || y < 4 || x > L.W - 4 || y > L.H - 4) bad += 50;
          T.forEach(function (o) { if (o !== a && o !== c && Math.hypot(x - o.x, y - o.y) < o.r + 5) bad += 5; });
        }
        if (bad < low) { low = bad; best = k; }
      });
      return best;
    }
    M.bands.forEach(function (b) {  /* one band between two tasks with many linked studies, from rim to rim */
      var a = L.tasks[b[0]], c = L.tasks[b[1]], dx = c.x - a.x, dy = c.y - a.y, d = Math.sqrt(dx * dx + dy * dy), u = dx / d, v = dy / d, g = d - a.r - c.r;
      if (g < 6) return;
      var x1 = a.x + u * a.r, y1 = a.y + v * a.r, x2 = c.x - u * c.r, y2 = c.y - v * c.r, k = bend(L.tasks, a, c, x1, y1, x2, y2, u, v, g);
      el("path", { "class": "mb", d: "M" + x1 + " " + y1 + "Q" + ((x1 + x2) / 2 - v * k) + " " + ((y1 + y2) / 2 + u * k) + " " + x2 + " " + y2, "stroke-width": Math.max(1.2, b[2] * (shape === "tall" ? .06 : .11)) }, gb);
    });
    L.tasks.forEach(function (t, k) {
      var white = el("circle", { cx: t.x, cy: t.y, r: t.r, fill: "#fff", "class": "mw" }, gh);
      white.style.pointerEvents = "none";
      var h = el("circle", { "class": "mh", cx: t.x, cy: t.y, r: t.r, fill: t.color, "data-k": k }, gh);
      var lines = t.name.split("|"), e = el("text", { "class": "mn", x: t.x, y: t.y - t.r - 6 - fs * 1.15 * (lines.length - 1), fill: t.color, "font-size": fs, "data-k": k, tabindex: 0, role: "button", "aria-label": lines.join(" ") + ", " + count(t.n) }, gn);
      lines.forEach(function (s, q) { el("tspan", { x: t.x, dy: q ? fs * 1.15 : 0 }, e).textContent = s; });
      h.addEventListener("click", function (ev) { if (nearest(ev, 14) < 0) { ev.stopPropagation(); setFocus(focus === k ? -1 : k); } });
      e.addEventListener("click", function (ev) { ev.stopPropagation(); setFocus(focus === k ? -1 : k); });
      e.addEventListener("keydown", function (ev) { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); setFocus(focus === k ? -1 : k); } });
    });
    dots = ST.map(function (s, i) { return el("circle", { "class": "md", r: R, fill: L.tasks[M.task[i]].color }, gd); });
    L.time = timeline();
    L.time.lab.forEach(function (q) { el("text", { "class": "my", x: q[0], y: L.time.y, "font-size": shape === "tall" ? 12 : 15 }, gy).textContent = q[1]; });
    var cols = shape === "tall" ? 2 : 3, per = Math.ceil(L.tasks.length / cols), gk = el("g", { "class": "mk" }, svg);  /* timeline: which color is which task */
    L.tasks.forEach(function (t, k) {
      var x = 8 + Math.floor(k / per) * (shape === "tall" ? 130 : 215), y = 14 + (k % per) * (shape === "tall" ? 21 : 26), g = el("g", { "class": "mg", "data-k": k, tabindex: 0, role: "button", "aria-label": t.name.replace("|", " ") + ", " + count(t.n) }, gk);
      el("circle", { cx: x, cy: y, r: R, fill: t.color }, g);
      el("text", { x: x + 12, y: y + fs * .35, "font-size": fs, fill: "#4a4b4f" }, g).textContent = t.name.replace("|", " ");
      g.addEventListener("click", function (ev) { ev.stopPropagation(); setFocus(focus === k ? -1 : k); });
      g.addEventListener("keydown", function (ev) { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); setFocus(focus === k ? -1 : k); } });
    });
    at = (view === "map" ? L.xy : L.time.pos).map(function (p) { return p.slice(); });
    put(view === "map" ? R : L.time.r);
    svg.addEventListener("pointermove", function (ev) { if (ev.pointerType !== "touch" && pinned < 0) point(nearest(ev, 16)); });
    svg.addEventListener("pointerleave", function () { if (pinned < 0) point(-1); });
    svg.addEventListener("click", function (ev) { var i = nearest(ev, ev.pointerType === "touch" ? 18 : 14); if (i >= 0) open(i); else { close(); setFocus(-1); } });
    close(); paint();
  }
  function put(r) { for (var i = 0; i < dots.length; i++) { dots[i].setAttribute("cx", at[i][0].toFixed(1)); dots[i].setAttribute("cy", at[i][1].toFixed(1)); if (r) dots[i].setAttribute("r", r.toFixed(2)); } }
  function nearest(ev, reach) {
    var m = svg.getScreenCTM(); if (!m) return -1;
    var x = (ev.clientX - m.e) / m.a, y = (ev.clientY - m.f) / m.d, best = -1, lim = Math.pow(view === "map" ? Math.min(reach, R * 1.9) : reach * .7, 2);
    for (var i = 0; i < at.length; i++) { var dx = at[i][0] - x, dy = at[i][1] - y, q = dx * dx + dy * dy; if (q < lim && lit(i)) { lim = q; best = i; } }
    return best;
  }
  function lit(i) { return (focus < 0 || M.task[i] === focus) && (!hits || hits[i]); }
  function paint() {  /* which studies are shown in full: a task, the ones found, or all */
    var some = focus >= 0 || !!hits;
    box.classList.toggle("dim", some); box.classList.toggle("time", view === "time");
    dots.forEach(function (d, i) { d.classList.toggle("on", some && lit(i)); });
    svg.querySelectorAll(".mn, .mh, .mg").forEach(function (e) { e.classList.toggle("on", +e.getAttribute("data-k") === focus || (focus < 0 && !!hits)); });
    if (focus >= 0) {
      var t = M.wide.tasks[focus], slug = (ST[M.task.indexOf(focus)].tags || []).filter(function (g) { return g.f === "task"; })[0];
      note.innerHTML = "<b>" + esc(t.name.replace("|", " ")) + ":</b> " + count(t.n) + (slug ? ". <a href=\"#tag/" + esc(slug.slug) + "\">See the list</a>" : "");
    } else if (hits) {
      var n = hits.filter(Boolean).length;
      note.textContent = n ? count(n) + (n === 1 ? " matches" : " match") + " \"" + find.value.trim() + "\"." : "No study matches \"" + find.value.trim() + "\".";
    } else note.textContent = INTRO;
  }
  function setFocus(k) { if (k === focus) return; focus = k; close(); paint(); }
  var shown = -1;
  function point(i) {  /* a study and the ones linked to it, drawn on top */
    if (i === shown) return;
    shown = i;
    while (top.firstChild) top.removeChild(top.firstChild);
    svg.style.cursor = i >= 0 ? "pointer" : "";
    if (i < 0) { tip.hidden = true; box.classList.toggle("dim", focus >= 0 || !!hits); return; }
    box.classList.add("dim");
    var r = view === "map" ? R : L.time.r;
    near[i].forEach(function (j) { el("line", { "class": "ml", x1: at[i][0], y1: at[i][1], x2: at[j][0], y2: at[j][1] }, top); });
    near[i].concat([i]).forEach(function (j) { el("circle", { cx: at[j][0], cy: at[j][1], r: j === i ? r * 1.75 : r * 1.25, fill: L.tasks[M.task[j]].color, stroke: "#fff", "stroke-width": 1.2 }, top); });
    if (pinned >= 0) { tip.hidden = true; return; }
    tip.innerHTML = "<b>" + esc(name(i)) + "</b>" + esc(title(i)); tip.hidden = false;
    var s = box.clientWidth / L.W, x = at[i][0] * s, y = at[i][1] * s, w = tip.offsetWidth, h = tip.offsetHeight;
    tip.style.left = Math.max(0, Math.min(box.clientWidth - w, x - w / 2)) + "px";
    tip.style.top = (y - h - 16 < 0 && y + h + 18 < box.clientHeight ? y + 16 : y - h - 14) + "px";
  }
  function open(i) {
    pinned = -1; point(-1); pinned = i; point(i);
    var s = ST[i], p = s.papers[0], doi = s.papers.filter(function (q) { return /^10\./.test(q.doi || ""); });
    var href = "#study/" + encodeURIComponent(s.id);
    card.innerHTML = "<button type=\"button\" class=\"mc-x\" aria-label=\"Close\">&times;</button><h3><a href=\"" + href + "\">" + esc(p.title) + "</a></h3><p>" + esc(p.authors) + "<br>" + esc([p.venue, p.year].filter(function (v, k) { return v && !(k && String(p.venue).indexOf(String(v)) >= 0); }).join(", ")) + "</p>" +
      "<p class=\"mc-links\"><a href=\"" + href + "\">Study page</a>" + doi.map(function (q, k) { return "<a href=\"https://doi.org/" + esc(q.doi) + "\" target=\"_blank\" rel=\"noopener\">Paper" + (doi.length > 1 ? " " + (k + 1) : "") + "</a>"; }).join("") +
      (s.links || []).map(function (q, k) { return "<a href=\"" + esc(q.url) + "\" target=\"_blank\" rel=\"noopener\">Data" + (s.links.length > 1 ? " " + (k + 1) : "") + "</a>"; }).join("") + "</p>" +
      (near[i].length ? "<ul class=\"mc-near\"><li>Closest studies</li>" + near[i].slice(0, 4).map(function (j) { return "<li><button type=\"button\" data-i=\"" + j + "\" title=\"" + esc(title(j)) + "\">" + esc(name(j)) + "</button></li>"; }).join("") + "</ul>" : "");
    card.hidden = false;
    if (getComputedStyle(card).position === "absolute") {
      var z = box.clientWidth / L.W, x = at[i][0] * z, y = at[i][1] * z, w = card.offsetWidth, h = card.offsetHeight;
      card.style.left = (x + 26 + w <= box.clientWidth ? x + 26 : Math.max(0, x - w - 26)) + "px";
      card.style.top = Math.max(0, Math.min(box.clientHeight - h, y - h / 2)) + "px";
    }
  }
  function close() { pinned = -1; card.hidden = true; if (svg) { shown = -2; point(-1); } }
  function go(v) {
    if (v === view) return;
    view = v; close(); paint();
    document.querySelectorAll(".map-views button").forEach(function (b) { b.setAttribute("aria-pressed", String(b.getAttribute("data-v") === v)); });
    var from = at.map(function (p) { return p.slice(); }), to = v === "map" ? L.xy : L.time.pos, r0 = v === "map" ? L.time.r : R, r1 = v === "map" ? R : L.time.r, t0 = 0;
    cancelAnimationFrame(raf);
    var step = function (t) {
      t0 = t0 || t; var q = calm ? 1 : Math.min(1, (t - t0) / 700), e = q < .5 ? 4 * q * q * q : 1 - Math.pow(2 - 2 * q, 3) / 2;
      for (var i = 0; i < at.length; i++) { at[i][0] = from[i][0] + (to[i][0] - from[i][0]) * e; at[i][1] = from[i][1] + (to[i][1] - from[i][1]) * e; }
      put(r0 + (r1 - r0) * e);
      if (q < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
  }
  tip = document.createElement("div"); tip.className = "map-tip"; tip.hidden = true; box.appendChild(tip);
  card = document.createElement("div"); card.className = "map-card"; card.hidden = true; box.appendChild(card);
  card.addEventListener("click", function (ev) {
    ev.stopPropagation();
    var b = ev.target.closest("button"); if (!b) return;
    if (b.classList.contains("mc-x")) close(); else { if (!lit(+b.getAttribute("data-i"))) { find.value = ""; hits = null; focus = -1; paint(); } open(+b.getAttribute("data-i")); }
  });
  document.querySelector(".map-views").addEventListener("click", function (ev) { var b = ev.target.closest("button"); if (b) go(b.getAttribute("data-v")); });
  find.addEventListener("input", function () {
    var q = fold(find.value).split(/\s+/).filter(Boolean);
    hits = q.join("").length < 2 ? null : words.map(function (w) { return q.every(function (t) { return w.indexOf(t) >= 0; }); });
    focus = -1; close(); paint();
  });
  find.addEventListener("keydown", function (ev) { if (ev.key === "Enter" && hits && hits.filter(Boolean).length === 1) open(hits.indexOf(true)); });
  document.addEventListener("keydown", function (ev) { if (ev.key === "Escape" && !document.querySelector("section[data-view=home]").hidden) { close(); setFocus(-1); } });
  document.addEventListener("click", function (ev) { if (pinned >= 0 && !box.contains(ev.target)) close(); });
  draw();
  if (window.ResizeObserver) new ResizeObserver(function () { if (box.clientWidth) draw(); }).observe(box);
})();
