// Site shortcuts: typing exactly a keyword and pressing Enter opens its site,
// as Chrome's search engines without a %s do. Keywords are the aliases of
// search engines (Settings > Search > Search Shortcuts) whose URL does not use
// the search terms; the add-engine dialog is patched to accept such a URL. As
// in Chrome, typing the keyword makes the site the top result of the address bar.

try {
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
  let shortcuts = new Map();
  const refresh = async () => {
    try {
      await SearchService.init();
      const map = new Map();
      for (const engine of await SearchService.getEngines()) {
        // An engine whose URL ignores the search terms gives the same one for
        // any two terms.
        const first = engine.getSubmission("probe-one");
        const second = engine.getSubmission("probe-two");
        if (first?.uri && !first.postData && first.uri.spec == second?.uri.spec) {
          for (const alias of engine.aliases) {
            map.set(alias.toLowerCase(), { url: first.uri.spec, name: engine.name });
          }
        }
      }
      // Page titles are looked up now so that the provider can answer at once:
      // results are ordered by arrival and the heuristic must come first.
      const { PlacesUtils } = ChromeUtils.importESModule(
        "resource://gre/modules/PlacesUtils.sys.mjs"
      );
      await Promise.all([...map.values()].map(async entry => {
        const page = await PlacesUtils.history.fetch(entry.url).catch(() => null);
        entry.title = page?.title || entry.name;
      }));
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

  let providerRegistered = false;
  const registerProvider = () => {
    if (providerRegistered) {
      return;
    }
    providerRegistered = true;
    // The top result for a typed keyword: the site itself, with its favicon and
    // its page title when history knows it.
    const { UrlbarProvider, UrlbarUtils } = ChromeUtils.importESModule(
      "moz-src:///browser/components/urlbar/UrlbarUtils.sys.mjs"
    );
    const { UrlbarProviderOpenTabs } = ChromeUtils.importESModule(
      "moz-src:///browser/components/urlbar/UrlbarProviderOpenTabs.sys.mjs"
    );
    const { ProvidersManager } = ChromeUtils.importESModule(
      "moz-src:///browser/components/urlbar/UrlbarProvidersManager.sys.mjs"
    );
    const { UrlbarResult } = ChromeUtils.importESModule(
      "chrome://browser/content/urlbar/UrlbarResult.mjs"
    );
    const { UrlbarShared } = ChromeUtils.importESModule(
      "chrome://browser/content/urlbar/UrlbarShared.mjs"
    );
    const keywordOf = context => context.trimmedSearchString.toLowerCase();

    class SiteShortcutsProvider extends UrlbarProvider {
      get name() {
        return "SiteShortcuts";
      }

      get type() {
        return UrlbarShared.PROVIDER_TYPE.HEURISTIC;
      }

      async isActive(context) {
        return !context.searchMode && shortcuts.has(keywordOf(context));
      }

      startQuery(context, addCallback) {
        const { url, title } = shortcuts.get(keywordOf(context));
        const payload = { url, title, icon: UrlbarShared.getIconForUrl(url) };
        // Already open in a tab: "Switch to this tab", as in Chrome.
        const withoutHash = u => u.replace(/#.*/, "");
        const openUrl = [...UrlbarProviderOpenTabs.getOpenTabUrls(context.isPrivate)
          .keys()].find(u => withoutHash(u) == withoutHash(url));
        if (openUrl) {
          payload.url = openUrl;
          payload.userContext = UrlbarUtils.getUserContextData(0);
          payload.tabGroup = null;
        }
        addCallback(this, new UrlbarResult({
          type: openUrl ? UrlbarShared.RESULT_TYPE.TAB_SWITCH
            : UrlbarShared.RESULT_TYPE.URL,
          source: openUrl ? UrlbarShared.RESULT_SOURCE.TABS
            : UrlbarShared.RESULT_SOURCE.OTHER_LOCAL,
          heuristic: true,
          payload,
          highlights: { title: UrlbarShared.HIGHLIGHT.TYPED },
        }));
      }
    }

    // Heuristic providers answer in order: this one goes first, ahead of the
    // default search.
    const manager = ProvidersManager.getInstanceForSap("urlbar");
    const provider = new SiteShortcutsProvider();
    manager.registerProvider(provider);
    manager.providers.splice(manager.providers.indexOf(provider), 1);
    manager.providers.unshift(provider);

    // No second "Search with <engine>" chip (Tab would enter a search-terms
    // mode) for a keyword: the site is the only answer, as in Chrome.
    for (const other of manager.providers) {
      if (["UrlbarProviderGlobalActions", "UrlbarProviderTabToSearch"].includes(other.name)) {
        const isActive = other.isActive.bind(other);
        other.isActive = (context, ...rest) =>
          shortcuts.has(keywordOf(context)) ? Promise.resolve(false)
            : isActive(context, ...rest);
      }
    }
  };

  Services.obs.addObserver(guard(win => {
    registerProvider();
    const urlbar = win.gURLBar;
    const field = urlbar.inputField;
    // Capture phase: runs before the urlbar's own Enter handling.
    field.addEventListener("keydown", e => {
      if (e.key != "Enter" || e.isComposing || urlbar.searchMode) {
        return;
      }
      // "Switch to this tab" is handled by the urlbar itself.
      const { UrlbarShared } = ChromeUtils.importESModule(
        "chrome://browser/content/urlbar/UrlbarShared.mjs"
      );
      if (urlbar.view.selectedResult?.type == UrlbarShared.RESULT_TYPE.TAB_SWITCH) {
        return;
      }
      // Without the autofilled (selected) tail: "gh" autofilling "github.com/".
      const value = field.value;
      const typed = field.selectionEnd == value.length
        ? value.slice(0, field.selectionStart) : value;
      const url = shortcuts.get(typed.trim().toLowerCase())?.url;
      if (url) {
        // The urlbar would navigate from its selected result (a search for the
        // keyword), not from the text, so open the site ourselves.
        e.preventDefault();
        e.stopImmediatePropagation();
        urlbar.view.close();
        win.openTrustedLinkIn(url, e.altKey || e.ctrlKey ? "tab" : "current");
      }
    }, true);
  }), "browser-delayed-startup-finished");
} catch (ex) {
  Components.utils.reportError(ex);
}
