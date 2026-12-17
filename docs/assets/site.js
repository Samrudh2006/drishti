document.documentElement.classList.add("js");
/* Drishti — 40 lines of behaviour. Nothing here is required to read the page. */
(function () {
  "use strict";

  /* The recording.
     The <video> carries no src until assets/hero.mp4 exists: add the file and
     one src attribute, and this reveals it. With no src there is no request,
     no 404 and no broken player, and the drawn still stays. */
  var video = document.getElementById("hero");
  var shot = video && video.closest(".shot");
  if (video && shot && video.getAttribute("src")) {
    video.addEventListener(
      "loadeddata",
      function () {
        shot.setAttribute("data-media", "ready");
        var playing = video.play();
        if (playing && playing.catch) playing.catch(function () {});
      },
      { once: true }
    );
    video.preload = "metadata";
    video.load();
  }

  /* The star count.
     Read once from the public API and rendered only if it is a real number.
     The badge itself is always there, as the invitation it is; the number is
     added only when the API answers with one above zero. A failed request, a
     rate limit or a zero leaves the word "Star" alone, so the bar never shows a
     count it did not just read, and never shows a zero dressed as a crowd. */
  var star = document.querySelector("[data-stars]");
  if (star && window.fetch) {
    fetch("https://api.github.com/repos/Samrudh2006/drishti", {
      headers: { Accept: "application/vnd.github+json" },
    })
      .then(function (response) {
        return response.ok ? response.json() : null;
      })
      .then(function (repo) {
        if (!repo || typeof repo.stargazers_count !== "number") return;
        if (!isFinite(repo.stargazers_count)) return;
        if (repo.stargazers_count < 1) return;
        star.textContent = "Star " + repo.stargazers_count.toLocaleString();
      })
      .catch(function () {});
  }

  /* The repair scene plays once, the first time it is on screen. */
  var scene = document.querySelector("[data-scene]");
  if (scene && "IntersectionObserver" in window) {
    var io = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) {
            scene.classList.add("is-running");
            io.disconnect();
          }
        });
      },
      { threshold: 0.35 }
    );
    io.observe(scene);
  }

  /* Copy a command. Falls back to a selection for file:// and old browsers. */
  function copy(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve, reject) {
      var box = document.createElement("textarea");
      box.value = text;
      box.setAttribute("readonly", "");
      box.style.position = "fixed";
      box.style.top = "-1000px";
      document.body.appendChild(box);
      box.select();
      try {
        document.execCommand("copy") ? resolve() : reject();
      } catch (err) {
        reject(err);
      } finally {
        document.body.removeChild(box);
      }
    });
  }

  Array.prototype.forEach.call(document.querySelectorAll(".copy"), function (button) {
    button.addEventListener("click", function () {
      var code = button.parentNode.querySelector("code");
      if (!code) return;
      copy(code.textContent.trim()).then(
        function () {
          button.textContent = "Copied";
          button.setAttribute("data-done", "1");
          setTimeout(function () {
            button.textContent = "Copy";
            button.removeAttribute("data-done");
          }, 1600);
        },
        function () {
          button.textContent = "Select it";
        }
      );
    });
  });

  var year = document.getElementById("year");
  if (year) year.textContent = new Date().getFullYear();
})();

/* One reveal, once per element. Elements only start hidden when this script
   has run, so a reader without JavaScript sees the whole page. */
(function () {
  var items = document.querySelectorAll("[data-reveal]");
  if (!items.length || !("IntersectionObserver" in window)) return;
  var io = new IntersectionObserver(function (entries) {
    entries.forEach(function (e) {
      if (!e.isIntersecting) return;
      e.target.classList.add("is-in");
      io.unobserve(e.target);
    });
  }, { rootMargin: "0px 0px -6% 0px", threshold: 0.06 });
  items.forEach(function (el) { io.observe(el); });
  /* Safety net: nothing stays faint because a scroll event was missed. */
  setTimeout(function () {
    items.forEach(function (el) { el.classList.add("is-in"); io.unobserve(el); });
  }, 1600);
})();

/* How it works, as a horizontal accordion: one column open across the page, the
   other three keeping their number and title in a strip. Closed, it is four
   equal headlines. The panels are not hidden in the markup, so a reader without
   this script sees all four stacked rather than an empty section. */
(function () {
  var loop = document.querySelector("[data-loop]");
  if (!loop) return;
  var cols = [].slice.call(loop.querySelectorAll(".loop__col"));
  var tabs = cols.map(function (c) { return c.querySelector(".loop__tab"); });
  var panels = cols.map(function (c) { return c.querySelector(".loop__panel"); });
  var phone = window.matchMedia("(max-width: 760px)");

  function shutAll() {
    loop.removeAttribute("data-open");
    cols.forEach(function (c) { c.removeAttribute("data-open-col"); });
    tabs.forEach(function (t) { t.setAttribute("aria-expanded", "false"); });
    panels.forEach(function (p) { p.hidden = true; });
  }

  function open(i) {
    shutAll();
    loop.setAttribute("data-open", String(i + 1));
    cols[i].setAttribute("data-open-col", "");
    tabs[i].setAttribute("aria-expanded", "true");
    panels[i].hidden = false;
  }

  shutAll();

  /* The section takes the height of its tallest step once, rather than letting
     each open state set its own: switching columns must not move the page. */
  function lockHeight() {
    if (phone.matches) {
      loop.style.minHeight = "";
      return;
    }
    var tallest = 0;
    for (var i = 0; i < cols.length; i++) {
      open(i);
      tallest = Math.max(tallest, loop.getBoundingClientRect().height);
    }
    /* The closed state carries a picture or a filled panel, so it can be the
       tallest of the five: measure it too, or closing a step moves the page. */
    shutAll();
    tallest = Math.max(tallest, loop.getBoundingClientRect().height);
    loop.style.minHeight = tallest ? Math.ceil(tallest) + "px" : "";
  }

  tabs.forEach(function (tab, i) {
    tab.addEventListener("click", function () {
      if (tab.getAttribute("aria-expanded") === "true") shutAll();
      else open(i);
    });
  });

  lockHeight();
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(lockHeight);
  window.addEventListener("load", lockHeight);
  window.addEventListener("resize", lockHeight, { passive: true });
})();
