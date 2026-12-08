// Chrome-like address bar icon: while typing, show the favicon of the website
// being autocompleted (or selected) in place of the search engine icon. The
// result rows of redirecting URLs get their destination's favicon too.

try {
  const { PlacesUtils } = ChromeUtils.importESModule(
    "resource://gre/modules/PlacesUtils.sys.mjs"
  );

  // A URL that redirects (gmail.com) has no icon of its own: Firefox saves it
  // for the destination only. Follows the redirects recorded in history, then
  // takes the icon the destination saved last, so that it matches what the
  // destination itself shows (see latest-favicon).
  const iconPage = async url => {
    const db = await PlacesUtils.promiseDBConnection();
    const hasIcon = page =>
      PlacesUtils.favicons.getFaviconForPage(Services.io.newURI(page));
    let page = url;
    for (let hop = 0; hop < 6; hop++) {
      if (await hasIcon(page)) {
        if (page == url) {
          return url;
        }
        break;
      }
      // Where the latest visit redirected (types 5 and 6). Older ones are not
      // followed: a page that once sent to a sign-in form may load since.
      const rows = await db.executeCached(
        `SELECT t.url FROM moz_historyvisits tv
         JOIN moz_places t ON t.id = tv.place_id
         WHERE tv.visit_type IN (5, 6) AND tv.from_visit = (
           SELECT v.id FROM moz_places s
           JOIN moz_historyvisits v ON v.place_id = s.id
           WHERE s.url_hash = hash(:page) AND s.url = :page
           ORDER BY v.visit_date DESC LIMIT 1)
         LIMIT 1`,
        { page }
      );
      if (!rows.length) {
        break;
      }
      page = rows[0].getResultByName("url");
    }
    // A page that moves to "#..." addresses once loaded (Gmail) saves its later
    // icons there: the most recently visited of them all wins.
    const rows = await db.executeCached(
      `SELECT p.url FROM moz_places d
       JOIN moz_places p ON p.origin_id = d.origin_id
       WHERE d.url_hash = hash(:page) AND d.url = :page
         AND (p.url = :page OR p.url BETWEEN :page || '#' AND :page || '$')
       ORDER BY p.last_visit_date DESC LIMIT 5`,
      { page }
    );
    for (const row of rows) {
      const candidate = row.getResultByName("url");
      if (await hasIcon(candidate)) {
        return candidate;
      }
    }
    return (await hasIcon(page)) ? page : url;
  };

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
    // URL -> page to take its icon from, forgotten when the urlbar is focused.
    const iconPages = new Map();

    // moz-button draws its icon with `content: var(--button-icon-content)`.
    const draw = url => button.style.setProperty(
      "--button-icon-content",
      `url("page-icon:${url.replace(/["\\\n\r]/g, encodeURIComponent)}")`
    );

    // The page to take the icon of `url` from, as far as known: `url` itself
    // until the lookup ends, which then redraws.
    const pageFor = url => {
      if (!iconPages.has(url)) {
        iconPages.set(url, url);
        iconPage(url).then(page => {
          iconPages.set(url, page);
          if (shown == url) {
            draw(page);
          }
          paintRows();
        }, Components.utils.reportError);
      }
      return iconPages.get(url);
    };

    const paintRows = () => {
      const view = urlbar.view;
      for (const row of view.panel.querySelectorAll(".urlbarView-row")) {
        const url = view.getResultFromElement(row)?.payload.url;
        const icon = row.querySelector(".urlbarView-favicon");
        if (!icon || !/^https?:/.test(url)) {
          continue;
        }
        const page = pageFor(url);
        // Only site icons are replaced, not "switch to tab" and the like. The
        // observer sees "src", so an unchanged one must not be set again.
        const src = icon.getAttribute("src");
        if (page != url && src != `page-icon:${page}` &&
            /^page-icon:|defaultFavicon/.test(src)) {
          icon.setAttribute("src", `page-icon:${page}`);
        }
      }
    };

    const update = () => {
      paintRows();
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
        draw(pageFor(url));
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
      iconPages.clear();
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
