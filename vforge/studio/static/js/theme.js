/**
 * Theme bootstrap (classic script, loaded in <head> so there is no flash of wrong theme).
 * Persists the choice in localStorage; dark is the default look.
 */
(function () {
  var KEY = "vf_studio_theme";
  var root = document.documentElement;

  function stored() {
    try { return localStorage.getItem(KEY); } catch (e) { return null; }
  }

  function initial() {
    var saved = stored();
    if (saved === "light" || saved === "dark") return saved;
    return "dark";
  }

  function apply(theme) {
    root.setAttribute("data-theme", theme);
  }

  apply(initial());

  document.addEventListener("click", function (ev) {
    var btn = ev.target.closest && ev.target.closest("[data-theme-toggle]");
    if (!btn) return;
    var next = root.getAttribute("data-theme") === "light" ? "dark" : "light";
    apply(next);
    try { localStorage.setItem(KEY, next); } catch (e) { /* storage unavailable: keep in-memory */ }
  });
})();
