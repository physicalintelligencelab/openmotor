/* Talks (site/parts/talks.*): recorded talks and lectures, from source/talks.json (meta in the catalog payload as "talks").
   #talks lists them all, #talks/<topic slug> one topic, #talks/first the talks marked as a good first watch. */
(function () {
  "use strict";
  var PARTS = window.OM_PARTS = window.OM_PARTS || {};
  var DATA = JSON.parse(document.getElementById("catalog-data").textContent);
  var TALKS = DATA.talks || [];
  if (!TALKS.length) return;

  (function () {
    var nav = document.querySelector(".site-nav");
    if (!nav || nav.querySelector('a[data-view="talks"]')) return;
    var a = document.createElement("a"); a.href = "#talks"; a.setAttribute("data-view", "talks"); a.textContent = "Talks";
    nav.insertBefore(a, nav.querySelector('a[data-view="about"]'));
  })();

  var TOPICS = ["Motor learning and adaptation", "Motor control and computation", "Neural basis", "Reaching and arm movements",
                "Hand and fingers", "Eye movements", "Speech", "Walking and balance", "Skill, sequences and sport",
                "Clinical and rehabilitation", "Development and aging", "Brain-computer interfaces"];
  var FIRST = "first";
  function $(s) { return document.querySelector(s); }
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function slug(s) { return s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, ""); }
  function fold(s) { return String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase(); }
  function length(m) { if (!m) return ""; return m < 60 ? m + " min" : Math.floor(m / 60) + " h " + (m % 60 < 10 ? "0" : "") + (m % 60) + " min"; }
  var BY_SLUG = {};
  TOPICS.forEach(function (t) { BY_SLUG[slug(t)] = t; });
  TALKS.forEach(function (t) { t._q = fold([t.speaker, t.affiliation, t.title, t.series, (t.topics || []).join(" ")].join(" ")); });
  function count(topic) { return TALKS.filter(function (t) { return topic === FIRST ? t.intro : (t.topics || []).indexOf(topic) >= 0; }).length; }
  var ST = { topic: "", q: "", sort: "new" };

  var used = TOPICS.filter(function (t) { return count(t) > 0; });
  $("#tk-topic").insertAdjacentHTML("beforeend", '<option value="' + FIRST + '">Good first watches</option>' +
    used.map(function (t) { return '<option value="' + esc(slug(t)) + '">' + esc(t) + "</option>"; }).join(""));
  $("#tk-nav").innerHTML = '<p class="task-nav-h">Topic</p>' +
    '<a href="#talks/' + FIRST + '" data-topic="' + FIRST + '">Good first watches <span>' + count(FIRST) + "</span></a>" +
    used.map(function (t) { return '<a href="#talks/' + esc(slug(t)) + '" data-topic="' + esc(slug(t)) + '">' + esc(t) + " <span>" + count(t) + "</span></a>"; }).join("");

  function item(t) {
    var thumb = t.thumb ? '<img src="' + esc(t.thumb) + '" alt="" loading="lazy" decoding="async">'
                        : '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="m10 8 6 4-6 4z"/></svg>';
    var who = esc(t.speaker) + (t.affiliation ? ", " + esc(t.affiliation) : "");
    var meta = [t.series, t.year].filter(Boolean).map(esc);
    if (t.intro) meta.push('<span class="tk-first">Good first watch</span>');
    return '<li class="tk-item"><a class="tk-thumb" href="' + esc(t.url) + '" target="_blank" rel="noopener" tabindex="-1" aria-hidden="true">' + thumb +
      (t.minutes ? '<span class="tk-len">' + length(t.minutes) + "</span>" : "") + "</a>" +
      '<div class="tk-body"><h3><a href="' + esc(t.url) + '" target="_blank" rel="noopener">' + esc(t.title) + "</a></h3>" +
      '<p class="tk-who">' + who + "</p>" + (meta.length ? '<p class="tk-meta">' + meta.join(" &middot; ") + "</p>" : "") +
      '<p class="tk-topics">' + (t.topics || []).map(function (x) { return '<a href="#talks/' + esc(slug(x)) + '">' + esc(x) + "</a>"; }).join("") + "</p></div></li>";
  }
  function render() {
    var words = fold(ST.q).split(/\s+/).filter(Boolean);
    var list = TALKS.filter(function (t) {
      if (ST.topic === FIRST && !t.intro) return false;
      if (ST.topic && ST.topic !== FIRST && (t.topics || []).indexOf(BY_SLUG[ST.topic]) < 0) return false;
      return words.every(function (w) { return t._q.indexOf(w) >= 0; });
    });
    list.sort(ST.sort === "speaker" ? function (a, b) { return fold(a.speaker.split(" ").pop()).localeCompare(fold(b.speaker.split(" ").pop())) || (b.year || 0) - (a.year || 0); }
                                    : function (a, b) { return ST.sort === "old" ? (a.year || 0) - (b.year || 0) : (b.year || 0) - (a.year || 0); });
    $("#tk-list").innerHTML = list.length ? list.map(item).join("") : '<li class="tk-none">No talks match. Try another search or topic.</li>';
    $("#tk-count").textContent = list.length === TALKS.length ? TALKS.length + (TALKS.length === 1 ? " talk" : " talks") : list.length + " of " + TALKS.length + " talks";
    $("#tk-clear").hidden = !(ST.topic || ST.q);
    $("#tk-topic").value = ST.topic;
    document.querySelectorAll("#tk-nav a").forEach(function (a) {
      var on = a.getAttribute("data-topic") === ST.topic;
      a.classList.toggle("active", on);
      if (on) a.setAttribute("aria-current", "true"); else a.removeAttribute("aria-current");
    });
  }
  function go(topic) { location.hash = topic ? "#talks/" + topic : "#talks"; }
  $("#tk-q").addEventListener("input", function () { ST.q = this.value; render(); });
  $("#tk-topic").addEventListener("change", function () { go(this.value); });
  $("#tk-sort").addEventListener("change", function () { ST.sort = this.value; render(); });
  $("#tk-clear").addEventListener("click", function () { ST.q = ""; $("#tk-q").value = ""; if (ST.topic) go(""); else render(); });

  PARTS.talks = {
    title: "Talks",
    onShow: function (arg) {
      ST.topic = arg === FIRST || BY_SLUG[arg] ? arg : "";
      render();
      if (ST.topic === FIRST) return "Good first watches | Talks";
      if (ST.topic) return BY_SLUG[ST.topic] + " | Talks";
    }
  };
})();
