// Chrome-like address bar icon: while typing, show the favicon of the website
// being autocompleted (or selected) in place of the search engine icon.

try {
  const setUp = win => {
    const urlbar = win.gURLBar;
    const button = urlbar?.querySelector(".searchmode-switcher");
    if (!button) {
      return;
    }

    // Icon URL being shown, and the one a navigation was started with (Enter or
    // a click on a row). The view closes right away, but until the page commits
    // pageproxystate stays "invalid" and the search engine icon would come back,
    // so the icon is kept until the identity icon takes over ("valid"), the user
    // focuses the urlbar again or a new result shows up.
    let shown = null;
    let pending = null;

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
      if (!url && pending && !urlbar.searchMode &&
          urlbar.getAttribute("pageproxystate") == "invalid") {
        return;
      }
      pending = null;
      shown = null;
      if (/^https?:/.test(url)) {
        shown = url;
        // moz-button draws its icon with `content: var(--button-icon-content)`.
        button.style.setProperty(
          "--button-icon-content",
          `url("page-icon:${url.replace(/["\\\n\r]/g, encodeURIComponent)}")`
        );
      } else {
        button.style.removeProperty("--button-icon-content");
      }
    };

    urlbar.inputField.addEventListener("keydown", e => {
      if (e.key == "Enter") {
        pending = shown;
      }
    }, true);
    urlbar.inputField.addEventListener("focus", () => {
      pending = null;
      update();
    });
    urlbar.view.panel.addEventListener("mouseup", e => {
      if (e.button == 0) {
        pending = shown;
      }
    }, true);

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
      attributeFilter: ["selected", "open", "usertyping", "searchmode", "src",
        "pageproxystate"],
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
