// Site shortcuts: typing exactly a keyword and pressing Enter opens its site,
// as Chrome's search engines without a %s do. Keywords come from
//  - search engines (Settings > Search > Search Shortcuts) whose URL does not
//    use the search terms, once the add-engine dialog accepts them (below),
//  - the optional single-line option: "gh=https://github.com yt=https://youtube.com"
//    (entries separated by spaces or commas, keyword and URL by the first "=").

try {
  const fromOption = new Map();
  for (const entry of "{{shortcuts}}".split(/[\s,]+/)) {
    const i = entry.indexOf("=");
    const key = entry.slice(0, i).toLowerCase();
    const url = entry.slice(i + 1);
    if (i > 0 && /^https?:\/\//.test(url)) {
      fromOption.set(key, url);
    }
  }

  // Keyword -> URL, rebuilt whenever the search engines change.
  let shortcuts = new Map(fromOption);
  const refresh = async () => {
    try {
      await Services.search.init();
      const map = new Map(fromOption);
      for (const engine of await Services.search.getEngines()) {
        const a = engine.getSubmission("a");
        const b = engine.getSubmission("b");
        if (a?.uri && !a.postData && a.uri.spec == b?.uri.spec) {
          for (const alias of engine.aliases) {
            map.set(alias.toLowerCase(), a.uri.spec);
          }
        }
      }
      shortcuts = map;
    } catch (ex) {
      Components.utils.reportError(ex);
    }
  };
  refresh();
  Services.obs.addObserver(refresh, "browser-search-engine-modified");

  // The add-engine dialog refuses a URL without %s: treat a valid http(s) URL
  // in its URL field as valid whatever the message.
  Services.obs.addObserver(win => {
    try {
      if (!win.location.href.endsWith("addEngine.xhtml")) {
        return;
      }
      const proto = win.HTMLInputElement.prototype;
      const original = proto.setCustomValidity;
      proto.setCustomValidity = function (message) {
        if (message && this.id == "engineUrl" &&
            /^https?:$/.test(win.URL.parse(this.value.trim())?.protocol)) {
          message = "";
        }
        return original.call(this, message);
      };
    } catch (ex) {
      Components.utils.reportError(ex);
    }
  }, "chrome-document-global-created");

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
} catch (ex) {
  Components.utils.reportError(ex);
}
