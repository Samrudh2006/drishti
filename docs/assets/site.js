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
     Samrudh2006/drishti is private today, so the API answers 404 and the badge
     stays hidden: no placeholder, no zero, no floor. The day the repo is public
     the same code starts showing the count with nothing to change. */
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
        star.textContent = "Star " + repo.stargazers_count.toLocaleString();
        star.parentNode.hidden = false;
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
