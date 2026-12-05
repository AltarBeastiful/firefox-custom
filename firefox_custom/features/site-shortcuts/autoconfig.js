// Site shortcuts: typing exactly a keyword and pressing Enter opens its site.
// The option is a single line: "gh=https://github.com yt=https://youtube.com"
// (entries separated by spaces or commas, keyword and URL by the first "=").

try {
  const shortcuts = new Map();
  for (const entry of "{{shortcuts}}".split(/[\s,]+/)) {
    const i = entry.indexOf("=");
    const key = entry.slice(0, i).toLowerCase();
    const url = entry.slice(i + 1);
    if (i > 0 && /^https?:\/\//.test(url)) {
      shortcuts.set(key, url);
    }
  }

  if (shortcuts.size) {
    Services.obs.addObserver(win => {
      try {
        const urlbar = win.gURLBar;
        // Capture phase: runs before the urlbar's own Enter handling, which
        // then reads the replaced value and navigates to it.
        urlbar.inputField.addEventListener("keydown", e => {
          if (e.key != "Enter" || urlbar.searchMode) {
            return;
          }
          const url = shortcuts.get(urlbar.value.trim().toLowerCase());
          if (url) {
            urlbar.value = url;
          }
        }, true);
      } catch (ex) {
        Components.utils.reportError(ex);
      }
    }, "browser-delayed-startup-finished");
  }
} catch (ex) {
  Components.utils.reportError(ex);
}
