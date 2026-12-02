// Chrome-like address bar icon: while typing, show the favicon of the website
// being autocompleted (or selected) in place of the search engine icon.

try {
  const setUp = win => {
    const urlbar = win.gURLBar;
    const button = urlbar?.querySelector(".searchmode-switcher");
    if (!button) {
      return;
    }

    const update = () => {
      const view = urlbar.view;
      let result = null;
      if (view.isOpen && !urlbar.searchMode) {
        result = view.selectedResult;
        if (!result && urlbar.hasAttribute("usertyping")) {
          const first = view.getResultAtIndex(0);
          result = first?.heuristic ? first : null;
        }
      }
      const url = result?.payload.url;
      if (/^https?:/.test(url)) {
        // moz-button draws its icon with `content: var(--button-icon-content)`.
        button.style.setProperty(
          "--button-icon-content",
          `url("page-icon:${url.replace(/["\\\n\r]/g, encodeURIComponent)}")`
        );
      } else {
        button.style.removeProperty("--button-icon-content");
      }
    };

    // "style" is left out of the filter, so update() does not trigger itself.
    new win.MutationObserver(() => {
      try {
        update();
      } catch (ex) {
        Components.utils.reportError(ex);
      }
    }).observe(urlbar, {
      subtree: true,
      childList: true,
      attributeFilter: ["selected", "open", "usertyping", "searchmode", "src"],
    });
  };

  // Fires once for every new browser window.
  Services.obs.addObserver(win => {
    try {
      setUp(win);
    } catch (ex) {
      Components.utils.reportError(ex);
    }
  }, "browser-delayed-startup-finished");
} catch (ex) {
  Components.utils.reportError(ex);
}
