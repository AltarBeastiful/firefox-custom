// Learned top result, as Chrome's address bar: Firefox's autofill only
// completes the start of an address, so "simplenote" never reaches
// app.simplenote.com and Enter searches instead. Here the top result is a page
// that
//  - you picked for exactly this text before (moz_inputhistory, use_count of at
//    least {{threshold}}), or
//  - has a title starting with the text and is a habit: at least {{min_visits}}
//    visits over at least {{min_days}} different days (from {{min_chars}} typed
//    characters),
// completed inline with the title (the rest selected) and shown as
// "title - domain". The search stays one arrow-down away.

try {
  let providerRegistered = false;
  const registerProvider = () => {
    if (providerRegistered) {
      return;
    }
    providerRegistered = true;
    const { UrlbarProvider, UrlbarUtils } = ChromeUtils.importESModule(
      "moz-src:///browser/components/urlbar/UrlbarUtils.sys.mjs"
    );
    const { UrlbarProviderOpenTabs } = ChromeUtils.importESModule(
      "moz-src:///browser/components/urlbar/UrlbarProviderOpenTabs.sys.mjs"
    );
    const { ProvidersManager } = ChromeUtils.importESModule(
      "moz-src:///browser/components/urlbar/UrlbarProvidersManager.sys.mjs"
    );
    const { UrlbarSearchUtils } = ChromeUtils.importESModule(
      "moz-src:///browser/components/urlbar/UrlbarSearchUtils.sys.mjs"
    );
    const { PlacesUtils } = ChromeUtils.importESModule(
      "resource://gre/modules/PlacesUtils.sys.mjs"
    );
    const { UrlbarResult } = ChromeUtils.importESModule(
      "chrome://browser/content/urlbar/UrlbarResult.mjs"
    );
    const { UrlbarShared } = ChromeUtils.importESModule(
      "chrome://browser/content/urlbar/UrlbarShared.mjs"
    );
    const THRESHOLD = {{threshold}};
    const manager = ProvidersManager.getInstanceForSap("urlbar");

    const MIN_CHARS = {{min_chars}};
    const MIN_VISITS = {{min_visits}};
    const MIN_DAYS = {{min_days}};
    const frecencyThreshold = () => PlacesUtils.history.pageFrecencyThreshold(90, 0, true);

    // The page for the text: the one picked most for exactly this input, else
    // the most frecent one whose title starts with it.
    const pageFor = async typed => {
      const conn = await PlacesUtils.promiseLargeCacheDBConnection();
      const lower = typed.toLowerCase();
      let rows = await conn.executeCached(
        `SELECT h.url, h.title
         FROM moz_inputhistory i JOIN moz_places h ON h.id = i.place_id
         JOIN moz_origins o ON o.id = h.origin_id
         WHERE i.input = :input AND i.use_count >= :threshold
           AND h.visit_count > 0 AND h.hidden = 0
           AND (o.block_until_ms IS NULL OR o.block_until_ms <= :now
             OR fixup_url(h.url) != fixup_url(o.host) || '/')
           AND (o.block_pages_until_ms IS NULL OR o.block_pages_until_ms <= :now
             OR fixup_url(h.url) = fixup_url(o.host) || '/')
         ORDER BY i.use_count DESC, h.frecency DESC, h.id DESC
         LIMIT 1`,
        { input: lower, threshold: THRESHOLD, now: Date.now() }
      );
      if (!rows.length && typed.length >= MIN_CHARS) {
        // A habit, not a page seen once: many visits, over several days. (Frecency
        // cannot tell, it is nearly the same for all pages here.)
        rows = await conn.executeCached(
          `SELECT h.url, h.title FROM moz_places h
           JOIN moz_origins o ON o.id = h.origin_id
           WHERE h.visit_count >= :visits AND h.hidden = 0
             AND h.title COLLATE NOCASE BETWEEN :typed AND :typed || X'FFFF'
             AND (SELECT COUNT(DISTINCT v.visit_date / 86400000000)
                  FROM moz_historyvisits v WHERE v.place_id = h.id) >= :days
             AND (o.block_until_ms IS NULL OR o.block_until_ms <= :now
               OR fixup_url(h.url) != fixup_url(o.host) || '/')
             AND (o.block_pages_until_ms IS NULL OR o.block_pages_until_ms <= :now
               OR fixup_url(h.url) = fixup_url(o.host) || '/')
           ORDER BY h.visit_count DESC, h.last_visit_date DESC, h.id DESC
           LIMIT 1`,
          { typed, visits: MIN_VISITS, days: MIN_DAYS, now: Date.now() }
        );
      }
      return rows.length
        ? { url: rows[0].getResultByName("url"), title: rows[0].getResultByName("title") }
        : null;
    };

    // Firefox's own autofill already completes the start of an address that
    // history knows well (and a page of it is the better answer then).
    const autofillCompletes = async typed => {
      const conn = await PlacesUtils.promiseLargeCacheDBConnection();
      const rows = await conn.executeCached(
        `SELECT 1 FROM moz_origins
         WHERE frecency >= :frecency AND prefix NOT IN ('about:', 'place:')
           AND (host BETWEEN :typed AND :typed || X'FFFF'
             OR host BETWEEN 'www.' || :typed AND 'www.' || :typed || X'FFFF')
         LIMIT 1`,
        { typed: typed.toLowerCase(), frecency: frecencyThreshold() }
      );
      return !!rows.length;
    };

    class LearnedTopResultProvider extends UrlbarProvider {
      #hits = new WeakMap();

      get name() {
        return "LearnedTopResult";
      }

      get type() {
        return UrlbarShared.PROVIDER_TYPE.HEURISTIC;
      }

      async isActive(context) {
        const typed = context.trimmedSearchString.toLowerCase();
        // Deleting, pasting, undoing (and typing again after a deletion, see
        // below): no completion, and the search stays on top.
        if (context.searchMode || !typed || !context.allowAutofill) {
          return false;
        }
        // A site shortcut for the same text comes first.
        const shortcuts = manager.providers.find(p => p.name == "SiteShortcuts");
        if (shortcuts && await shortcuts.isActive(context)) {
          return false;
        }
        const hit = await pageFor(context.trimmedSearchString);
        if (!hit || await autofillCompletes(typed)) {
          return false;
        }
        this.#hits.set(context, hit);
        return true;
      }

      startQuery(context, addCallback) {
        const { url, title } = this.#hits.get(context);
        const payload = { url, title: title || url, icon: UrlbarShared.getIconForUrl(url) };
        // Already open in a tab: "Switch to this tab", as in Chrome.
        const withoutHash = u => u.replace(/#.*/, "");
        const openUrl = [...UrlbarProviderOpenTabs.getOpenTabUrls(context.isPrivate)
          .keys()].find(u => withoutHash(u) == withoutHash(url));
        if (openUrl) {
          payload.url = openUrl;
          payload.userContext = UrlbarUtils.getUserContextData(0);
          payload.tabGroup = null;
        }
        // Chrome's inline completion: the typed text, then the rest of the title
        // selected. Enter opens the page, whatever the field shows.
        const typed = context.trimmedSearchString;
        const complete = Services.prefs.getBoolPref("browser.urlbar.autoFill", true) &&
          title?.toLowerCase().startsWith(typed.toLowerCase());
        const value = complete ? typed + title.slice(typed.length) : typed;
        addCallback(this, new UrlbarResult({
          type: openUrl ? UrlbarShared.RESULT_TYPE.TAB_SWITCH
            : UrlbarShared.RESULT_TYPE.URL,
          source: openUrl ? UrlbarShared.RESULT_SOURCE.TABS
            : UrlbarShared.RESULT_SOURCE.HISTORY,
          heuristic: true,
          // "adaptive_url": Firefox records the pick as input history itself.
          autofill: {
            value,
            selectionStart: typed.length,
            selectionEnd: value.length,
            type: "adaptive_url",
            adaptiveHistoryInput: typed.toLowerCase(),
            noVisitAction: true,
          },
          payload,
          highlights: { title: UrlbarShared.HIGHLIGHT.TYPED },
        }));
        // Firefox keeps a single heuristic result and drops the default search
        // it would have shown: put that search right below, one arrow-down away.
        const engine = UrlbarSearchUtils.getDefaultEngine(context.isPrivate);
        if (engine) {
          const query = context.trimmedSearchString;
          addCallback(this, new UrlbarResult({
            type: UrlbarShared.RESULT_TYPE.SEARCH,
            source: UrlbarShared.RESULT_SOURCE.SEARCH,
            suggestedIndex: 1,
            payload: {
              engine: engine.name,
              icon: UrlbarShared.ICON.SEARCH_GLASS,
              query,
              title: query,
            },
          }));
        }
      }

      // Firefox records the pick of the page itself (adaptive_url) but not a
      // switch to its open tab: do it here, so that using the row keeps it learned.
      onEngagement(context, controller, details) {
        const result = details?.result;
        if (result?.providerName != this.name || details.selType == "dismiss" ||
            result.type != UrlbarShared.RESULT_TYPE.TAB_SWITCH) {
          return;
        }
        UrlbarUtils.addToInputHistory(
          result.payload.url, context.trimmedSearchString
        ).catch(Components.utils.reportError);
      }
    }

    // Heuristic providers answer in order, results by arrival: first, ahead of
    // the default search, like the site shortcuts.
    const provider = new LearnedTopResultProvider();
    manager.registerProvider(provider);
    manager.providers.splice(manager.providers.indexOf(provider), 1);
    manager.providers.unshift(provider);
  };

  // Chrome shows where the completion leads, after the field text, in blue
  // ("simple[note] - app.simplenote.com"). It is only drawn over the field, as a
  // hint: what Enter opens and what is edited stay the field text.
  const addAddressHint = win => {
    const doc = win.document;
    const urlbar = win.gURLBar;
    const field = urlbar.inputField;
    const hint = doc.createElementNS("http://www.w3.org/1999/xhtml", "span");
    Object.assign(hint.style, {
      position: "fixed", display: "none", pointerEvents: "none", whiteSpace: "pre",
      overflow: "hidden", textOverflow: "ellipsis", color: "#8ab4f8", zIndex: "2147483647",
    });
    doc.documentElement.appendChild(hint);
    const canvas = doc.createElementNS("http://www.w3.org/1999/xhtml", "canvas").getContext("2d");

    const hide = () => { hint.style.display = "none"; };
    const show = () => {
      const result = urlbar._resultForCurrentValue;
      const value = field.value;
      if (!urlbar.focused || result?.providerName != "LearnedTopResult" ||
          !result.autofill || value != result.autofill.value ||
          value.toLowerCase() != (result.payload.title || "").toLowerCase()) {
        return hide();
      }
      const style = win.getComputedStyle(field);
      canvas.font = style.font;
      const rect = field.getBoundingClientRect();
      const left = rect.left + parseFloat(style.paddingLeft) +
        canvas.measureText(value).width - field.scrollLeft;
      const maxWidth = rect.right - left - 40;
      if (maxWidth < 60) {
        return hide();
      }
      const address = result.payload.url.replace(/^[a-z][a-z0-9+.-]*:\/\/(?:www\.)?/i, "");
      hint.textContent = " - " + address;
      Object.assign(hint.style, {
        display: "block", font: style.font, left: left + "px", top: rect.top + "px",
        height: rect.height + "px", lineHeight: rect.height + "px", maxWidth: maxWidth + "px",
      });
    };

    const view = urlbar.view;
    const onQueryResults = view.onQueryResults.bind(view);
    view.onQueryResults = (...args) => {
      const out = onQueryResults(...args);
      // The field is completed once the results are handled, and moves while
      // the panel opens.
      win.setTimeout(show, 0);
      win.setTimeout(show, 120);
      return out;
    };
    field.addEventListener("input", hide);
    field.addEventListener("blur", hide);
    field.addEventListener("keydown", e => { if (e.key == "Enter" || e.key == "Escape") hide(); });
    field.addEventListener("scroll", show);
  };

  // As in Chrome: once the user deletes text, nothing completes again until the
  // field is emptied or left, so typing on keeps the search on top. Firefox
  // completes again at the next typed character; its own check is the place to say no.
  const stopCompletingAfterDeletion = win => {
    const urlbar = win.gURLBar;
    const field = urlbar.inputField;
    let deleted = false;
    const maybeAutofillPlaceholder = urlbar._maybeAutofillPlaceholder.bind(urlbar);
    urlbar._maybeAutofillPlaceholder = value => {
      if (deleted) {
        urlbar._autofillPlaceholder = null;
        return false;
      }
      return maybeAutofillPlaceholder(value);
    };
    field.addEventListener("beforeinput", e => {
      if (field.value && field.selectionStart == 0 && field.selectionEnd == field.value.length) {
        // Everything selected, then replaced or deleted: a fresh start.
        deleted = false;
      } else if (e.inputType?.startsWith("delete")) {
        deleted = true;
      }
    }, true);
    field.addEventListener("input", () => {
      if (!field.value) {
        deleted = false;
      }
    });
    field.addEventListener("blur", () => { deleted = false; });
    field.addEventListener("focus", () => { deleted = false; });
  };

  Services.obs.addObserver(win => {
    try {
      registerProvider();
      addAddressHint(win);
      stopCompletingAfterDeletion(win);
    } catch (ex) {
      Components.utils.reportError(ex);
    }
  }, "browser-delayed-startup-finished");
} catch (ex) {
  Components.utils.reportError(ex);
}
