// The /learn/ replays. Each one is a terminal recording, readable as it is; this
// plays it: types each command, then shows its output a line at a time. Nothing is
// fetched. With reduced motion asked for, the recording is left as it is.
(function () {
  "use strict";
  if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  var SPEEDS = [1, 2, 4];

  document.querySelectorAll("[data-replay]").forEach(function (fig) {
    var code = fig.querySelector(".replay-screen code");
    var screen = fig.querySelector(".replay-screen");
    var bar = fig.querySelector(".replay-bar");
    if (!code || !screen || !bar) return;
    Array.prototype.slice.call(code.childNodes).forEach(function (n) {
      if (n.nodeType === 3 && !n.textContent.trim()) code.removeChild(n);
    });
    fig.classList.add("js");
    var items = Array.prototype.slice.call(code.children);
    items.forEach(function (el) {
      var target = el.querySelector(".r-text") || el;
      el.dataset.full = target.textContent;
    });

    var play = button("Play"), speed = button("1×");
    speed.setAttribute("aria-label", "Playback speed");
    bar.appendChild(speed);
    bar.appendChild(play);
    var timer = null, playing = false, s = 0;

    function button(label) {
      var b = document.createElement("button");
      b.type = "button"; b.className = "replay-btn"; b.textContent = label;
      return b;
    }
    function wait(ms, fn) { timer = setTimeout(fn, ms / SPEEDS[s]); }
    function bottom() { screen.scrollTop = screen.scrollHeight; }
    function showAll() {
      items.forEach(function (el) {
        el.hidden = false;
        (el.querySelector(".r-text") || el).textContent = el.dataset.full;
      });
    }
    function stop(label) {
      clearTimeout(timer); playing = false; showAll(); play.textContent = label || "Play";
    }
    function start() {
      clearTimeout(timer); playing = true; play.textContent = "Stop";
      items.forEach(function (el) { el.hidden = true; });
      screen.scrollTop = 0;
      var i = 0;
      (function next() {
        if (i >= items.length) { stop("Play again"); bottom(); return; }
        var el = items[i++], full = el.dataset.full;
        el.hidden = false;
        if (el.classList.contains("r-cmd")) {
          var t = el.querySelector(".r-text"), k = 0;
          t.textContent = "";
          (function type() {
            t.textContent = full.slice(0, ++k); bottom();
            if (k < full.length) wait(22, type); else wait(450, next);
          })();
        } else if (el.classList.contains("r-out")) {
          var lines = full.split("\n"), n = 0;
          (function line() {
            el.textContent = lines.slice(0, ++n).join("\n"); bottom();
            if (n < lines.length) wait(35, line); else wait(900, next);
          })();
        } else {
          bottom(); wait(el.classList.contains("r-say") ? 1100 : 350, next);
        }
      })();
    }
    play.addEventListener("click", function () { if (playing) stop(); else start(); });
    speed.addEventListener("click", function () {
      s = (s + 1) % SPEEDS.length; speed.textContent = SPEEDS[s] + "×";
    });
  });
})();
