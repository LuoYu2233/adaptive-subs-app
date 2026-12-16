// In the program's window, a link to a web page (website, Edge store, 爱发电, dictionary ...) opens in the
// browser the extension lives in (the server picks it: that browser, else Edge, else Chrome, else the default).
// Without this the window would hand it to the system default browser. In an ordinary browser tab: no change.
(function () {
  const inApp = () => !!window.pywebview || new URLSearchParams(location.search).has("app");

  function openUrl(url, browser) {
    return fetch("/api/open-url", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Adaptive-Subs": "1" },
      body: JSON.stringify(browser ? { url, browser } : { url }),
    }).then((r) => { if (!r.ok) throw new Error(String(r.status)); });
  }
  window.asubsOpenUrl = (url, browser) => {
    if (!inApp()) { window.open(url, "_blank", "noopener"); return Promise.resolve(); }
    return openUrl(url, browser).catch(() => { window.open(url, "_blank", "noopener"); });
  };

  document.addEventListener("click", (e) => {
    if (e.defaultPrevented || e.button !== 0 || !inApp()) return;
    const a = e.target.closest && e.target.closest("a[href]");
    if (!a || a.hasAttribute("download") || a.dataset.web !== undefined) return;   // data-web: the page opens it itself
    let url;
    try { url = new URL(a.getAttribute("href"), location.href); } catch (err) { return; }
    if (!/^https?:$/.test(url.protocol) || url.origin === location.origin) return;
    e.preventDefault();
    window.asubsOpenUrl(url.href, a.dataset.browser);
  }, true);
})();
