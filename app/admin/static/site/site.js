// VanakkamIQ website: rotating headline, the example-call player (one call per kind of business, voice only),
// the kinds-of-business tabs (kept in step with the player) and the demo form.
(function () {
  "use strict";
  var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // ---- rotating words ---------------------------------------------------------------------
  var words = document.querySelectorAll(".rot");
  var current = 0;
  if (words.length > 1 && !reduceMotion) {
    setInterval(function () {
      var prev = words[current];
      current = (current + 1) % words.length;
      prev.classList.remove("is-on");
      prev.classList.add("is-out");
      words[current].classList.remove("is-out");
      words[current].classList.add("is-on");
      setTimeout(function () { prev.classList.remove("is-out"); }, 650);
    }, 2600);
  }

  // ---- example calls ------------------------------------------------------------------------
  var player = document.querySelector("[data-player]");
  var dataEl = document.getElementById("calls-data");
  if (player && dataEl) {
    var calls = JSON.parse(dataEl.textContent);
    var audios = {};
    document.querySelectorAll("[data-audio]").forEach(function (a) { audios[a.getAttribute("data-audio")] = a; });
    var callId = player.getAttribute("data-current");
    var bar = player.querySelector("[data-bar]");
    var marks = player.querySelector("[data-marks]");
    var timeEl = player.querySelector("[data-time]");
    var seek = player.querySelector("[data-seek]");
    var vizBars = Array.prototype.slice.call(player.querySelectorAll("[data-viz] span"));

    var fmt = function (s) { s = Math.floor(s || 0); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); };
    var audio = function () { return audios[callId]; };
    var playing = function () { var a = audio(); return a && !a.paused && !a.ended; };

    function drawMarks() {
      var call = calls[callId];
      marks.textContent = "";
      document.querySelectorAll('.player-view[data-view="' + callId + '"] .moments li').forEach(function (li) {
        var m = document.createElement("span");
        m.style.left = (100 * Number(li.getAttribute("data-at")) / call.duration).toFixed(2) + "%";
        marks.appendChild(m);
      });
    }

    function render() {
      var call = calls[callId];
      var a = audio();
      var t = a ? a.currentTime : 0;
      var on = playing();
      bar.style.width = Math.min(100, (t / call.duration) * 100).toFixed(2) + "%";
      timeEl.textContent = fmt(t) + " / " + fmt(call.duration);

      // Who is speaking: the last line that has started (nobody, before the call starts or once it's over).
      var speaking = "";
      if (on || t > 0) {
        for (var i = 0; i < call.lines.length; i++) if (call.lines[i][1] <= t) speaking = call.lines[i][0];
        if (a && a.ended) speaking = "";
      }
      player.setAttribute("data-speaking", on ? speaking : "");
      player.classList.toggle("is-playing", on);

      // What to listen for: done once its moment has passed, highlighted while it's happening.
      var items = document.querySelectorAll('.player-view[data-view="' + callId + '"] .moments li');
      var active = -1;
      items.forEach(function (li, n) { if (t > 0 && Number(li.getAttribute("data-at")) <= t) active = n; });
      items.forEach(function (li, n) {
        li.classList.toggle("is-done", n < active || (n === active && a && a.ended));
        li.classList.toggle("is-on", n === active && !(a && a.ended));
      });

      // Every play button and label shows the state of the selected call.
      document.querySelectorAll("[data-toggle-play]").forEach(function (b) { b.classList.toggle("is-playing", on); });
      document.querySelectorAll("[data-toggle-play].play").forEach(function (b) { b.setAttribute("aria-label", on ? "Pause the call" : "Play the call"); });
      document.querySelectorAll("[data-play-label]").forEach(function (el) { el.textContent = on ? "Pause the call" : "Hear the call"; });
      document.querySelectorAll("[data-play]").forEach(function (b) {
        var mine = b.getAttribute("data-play") === callId;
        b.classList.toggle("is-playing", mine && on);
        var text = b.querySelector("[data-play-text]");
        if (!text.getAttribute("data-idle")) text.setAttribute("data-idle", text.textContent);
        text.textContent = mine && on ? "Pause the call" : text.getAttribute("data-idle");
      });
      document.querySelectorAll("[data-mini-bar]").forEach(function (m) {
        var mine = m.closest("[data-view]").getAttribute("data-view") === callId;
        m.style.width = mine ? Math.min(100, (t / call.duration) * 100).toFixed(2) + "%" : "0";
      });
    }

    function pauseAll() { Object.keys(audios).forEach(function (k) { audios[k].pause(); }); }

    function select(id) {
      if (!calls[id] || !audios[id]) return;
      if (id !== callId) {
        pauseAll();
        audios[id].currentTime = 0;
      }
      callId = id;
      player.setAttribute("data-current", id);
      document.querySelectorAll("[data-pick]").forEach(function (b) {
        b.setAttribute("aria-selected", b.getAttribute("data-pick") === id ? "true" : "false");
      });
      document.querySelectorAll("[data-view]").forEach(function (v) { v.hidden = v.getAttribute("data-view") !== id; });
      drawMarks();
      render();
    }

    // Sound level for the bars, from the audio itself when the browser allows it; a gentle animation otherwise.
    var analyser = null, levels = null, ctx = null, sources = {};
    function connect(a, id) {
      try {
        var AC = window.AudioContext || window.webkitAudioContext;
        if (!AC) return;
        if (!ctx) {
          ctx = new AC();
          analyser = ctx.createAnalyser();
          analyser.fftSize = 128;
          analyser.smoothingTimeConstant = 0.7;
          analyser.connect(ctx.destination);
          levels = new Uint8Array(analyser.frequencyBinCount);
        }
        if (ctx.state === "suspended") ctx.resume();
        if (!sources[id]) { sources[id] = ctx.createMediaElementSource(a); sources[id].connect(analyser); }
      } catch (e) { analyser = null; }
    }
    function animate() {
      if (playing() && analyser && !reduceMotion) {
        analyser.getByteFrequencyData(levels);
        var mid = (vizBars.length - 1) / 2;
        vizBars.forEach(function (b, n) {
          var bin = 1 + Math.floor(Math.abs(n - mid) / mid * 24);
          b.style.transform = "scaleY(" + Math.max(0.08, levels[bin] / 255).toFixed(3) + ")";
        });
        player.classList.add("has-levels");
      } else {
        player.classList.remove("has-levels");
        vizBars.forEach(function (b) { b.style.transform = ""; });
      }
      requestAnimationFrame(animate);
    }
    requestAnimationFrame(animate);

    function toggle(id) {
      if (id) select(id);
      var a = audio();
      if (!a) return;
      if (a.paused || a.ended) {
        pauseAll();
        if (a.ended) a.currentTime = 0;
        connect(a, callId);
        var p = a.play();
        if (p && p.catch) p.catch(function () { render(); });
      } else {
        a.pause();
      }
    }

    Object.keys(audios).forEach(function (id) {
      var a = audios[id];
      ["timeupdate", "play", "pause", "ended", "seeked"].forEach(function (ev) {
        a.addEventListener(ev, function () { if (id === callId) render(); });
      });
    });
    document.querySelectorAll("[data-pick]").forEach(function (b) {
      b.addEventListener("click", function () { select(b.getAttribute("data-pick")); });
    });
    document.querySelectorAll("[data-toggle-play]").forEach(function (b) {
      b.addEventListener("click", function () { toggle(); });
    });
    document.querySelectorAll("[data-play]").forEach(function (b) {
      b.addEventListener("click", function () {
        var id = b.getAttribute("data-play");
        if (id === callId && playing()) { audio().pause(); } else { toggle(id); }
      });
    });
    seek.addEventListener("click", function (e) {
      var a = audio(), r = seek.getBoundingClientRect();
      if (!a) return;
      a.currentTime = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * calls[callId].duration;
      render();
    });

    // Arrow keys move between tabs (both tab lists).
    document.querySelectorAll("[role=tablist]").forEach(function (list) {
      list.addEventListener("keydown", function (e) {
        if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
        var tabs = Array.prototype.slice.call(list.querySelectorAll("[role=tab]"));
        var n = tabs.indexOf(document.activeElement);
        if (n < 0) return;
        var next = tabs[(n + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
        next.focus();
        next.click();
      });
    });

    // /for/<kind> arrives as /?b=<kind>#businesses: open that tab.
    var wanted = /[?&]b=([a-z-]+)/.exec(location.search);
    var tab = wanted && document.querySelector('[data-slug="' + wanted[1] + '"]');
    if (tab) select(tab.getAttribute("data-pick")); else select(callId);
  }

  // ---- demo form ----------------------------------------------------------------------------
  var form = document.querySelector("[data-demo-form]");
  var status = document.querySelector("[data-form-status]");
  function say(text, ok) { status.textContent = text; status.className = "form-status wide " + (ok ? "ok" : "err"); }

  if (form && /[?&](demo|request)=sent/.test(location.search)) say("Thanks! We'll be in touch soon. We're here to help.", true);

  // "Book a demo" for a kind of business preselects it (from a tab, or /?type=restaurant#demo).
  var typeSelect = form && form.querySelector("select[name=business_type]");
  function preselect(type) {
    if (typeSelect && typeSelect.querySelector('option[value="' + type + '"]')) typeSelect.value = type;
  }
  var typeMatch = /[?&]type=([a-z]+)/.exec(location.search);
  if (typeMatch) preselect(typeMatch[1]);
  document.querySelectorAll("[data-demo-type]").forEach(function (a) {
    a.addEventListener("click", function () { preselect(a.getAttribute("data-demo-type")); });
  });

  if (form) {
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var data = new FormData(form);
      if (!String(data.get("name") || "").trim() || !String(data.get("business_name") || "").trim()) {
        say("Please tell us your name and your business's name.", false);
        return;
      }
      if (!String(data.get("email") || "").trim() && !String(data.get("phone") || "").trim()) {
        say("Please leave an email or a phone number so we can reach you.", false);
        return;
      }
      var button = form.querySelector("button[type=submit]");
      button.disabled = true;
      say("Sending…", true);
      fetch(form.getAttribute("action"), { method: "POST", body: data, headers: { Accept: "application/json" } })
        .then(function (r) { return r.json().then(function (j) { return { ok: r.ok && j.ok, message: j.message }; }); })
        .then(function (res) {
          say(res.message || (res.ok ? "Thanks!" : "Something went wrong."), res.ok);
          if (res.ok) form.reset();
        })
        .catch(function () { say("We couldn't send that just now. Please email info@nativemindsai.com.", false); })
        .then(function () { button.disabled = false; });
    });
  }
})();
