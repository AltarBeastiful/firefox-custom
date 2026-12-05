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

  // There is no Services.search in Firefox 161; the dialog uses this module.
  const { SearchService } = ChromeUtils.importESModule(
    "moz-src:///toolkit/components/search/SearchService.sys.mjs"
  );

  const guard = fn => (...args) => {
    try {
      return fn(...args);
    } catch (ex) {
      Components.utils.reportError(ex);
      return undefined;
    }
  };

  // Keyword -> URL, rebuilt whenever the search engines change.
  let shortcuts = new Map(fromOption);
  const refresh = async () => {
    try {
      await SearchService.init();
      const map = new Map(fromOption);
      for (const engine of await SearchService.getEngines()) {
        // An engine whose URL ignores the search terms gives the same one for
        // any two terms.
        const first = engine.getSubmission("probe-one");
        const second = engine.getSubmission("probe-two");
        if (first?.uri && !first.postData && first.uri.spec == second?.uri.spec) {
          for (const alias of engine.aliases) {
            map.set(alias.toLowerCase(), first.uri.spec);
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

  // The add-engine dialog refuses a URL without %s. Its document is still
  // about:blank when its window is created, so the check is made at call time:
  // a valid http(s) URL in its URL field is accepted whatever the message.
  Services.obs.addObserver(guard(win => {
    const proto = win.HTMLInputElement.prototype;
    const original = proto.setCustomValidity;
    proto.setCustomValidity = function (message) {
      if (message && this.id == "engineUrl" &&
          this.ownerDocument.location.href.endsWith("addEngine.xhtml") &&
          /^https?:$/.test(win.URL.parse(this.value.trim())?.protocol)) {
        message = "";
      }
      return original.call(this, message);
    };
  }), "chrome-document-global-created");

  Services.obs.addObserver(guard(win => {
    const urlbar = win.gURLBar;
    const field = urlbar.inputField;
    // Capture phase: runs before the urlbar's own Enter handling, which
    // then reads the replaced value and navigates to it.
    field.addEventListener("keydown", e => {
      if (e.key != "Enter" || e.isComposing || urlbar.searchMode) {
        return;
      }
      // Without the autofilled (selected) tail: "gh" autofilling "github.com/".
      const value = field.value;
      const typed = field.selectionEnd == value.length
        ? value.slice(0, field.selectionStart) : value;
      const url = shortcuts.get(typed.trim().toLowerCase());
      if (url) {
        urlbar.value = url;
      }
    }, true);
  }), "browser-delayed-startup-finished");
} catch (ex) {
  Components.utils.reportError(ex);
}
