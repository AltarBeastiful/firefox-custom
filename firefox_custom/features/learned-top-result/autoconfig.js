// Learned top result, as Chrome's address bar: Firefox's autofill only
// completes the start of an address, and ranks hosts by a frecency that is almost
// flat in a long-lived profile, so "simplenote" never reaches app.simplenote.com
// and "mu" may complete musescore.com for someone who types "music" every day.
// Here the top result is the page the typed text most plausibly stands for, from
// what the user did (see chooseCompletion below for the rules):
//  - pages picked for exactly the typed text, or for a text it is the start of
//    ("mu" for "music"), moz_inputhistory;
//  - pages whose title or host starts with the text and that are a habit: at
//    least min_visits visits over at least min_days different days;
// and only when one clearly beats the others. It is completed inline (the rest
// selected) and shown as "title - domain". The search stays one arrow-down away.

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
    const manager = ProvidersManager.getInstanceForSap("urlbar");

    // <matcher>
    // Pure (no Firefox API): tested with node on tests/matching/cases.json.
    //
    // typed: what the user typed. candidates: pages, one object each:
    //   { url, title, host, root (the site's home page), visits, days (distinct
    //     days with a visit), idleDays (since the last visit),
    //     inputs: [[text typed before and then picked this page for, use_count]] }
    // cfg: the numbers, see the feature options.
    // Returns { url, title, text, reason } or null. text is what can follow the
    // typed text inline (null: nothing), reason is "exact", "learned" or "habit".
    //
    // Evidence is counted in "uses": a pick (use_count, which Firefox decays) is
    // one use; a habit is one use per cfg.daysPerUse days of visits (capped).
    //  1. A page picked for exactly the typed text at least cfg.threshold times
    //     wins, unless another site was picked nearly as much for it.
    //  2. Otherwise a page is eligible with picks for the typed text or for a text
    //     it is the start of (at least cfg.prefixPicks, from cfg.minCharsLearned
    //     characters), or as a habit whose title or home page host starts with
    //     the text (from cfg.minChars characters). The eligible site with most
    //     uses wins, if it has cfg.ratio times the uses of every other site.
    //  Pages not visited for cfg.maxIdleDays are ignored. Pages of one site never
    //  compete; the page of that site picked most for the text is chosen. A text
    //  that only extends a learned one ("a" learned, "ab" typed) is no evidence.
    const chooseCompletion = (typed, candidates, cfg) => {
      const text = typed.trim().toLowerCase();
      const n = text.length;
      if (!n) {
        return null;
      }
      const noWww = host => (host || "").toLowerCase().replace(/^www\./, "");
      const sum = (list, keep) =>
        list.filter(([input]) => keep(input.toLowerCase())).reduce((t, [, use]) => t + use, 0);
      const evidence = candidates
        .filter(c => c.idleDays == null || c.idleDays <= cfg.maxIdleDays)
        .map(c => {
          const inputs = c.inputs || [];
          const exact = sum(inputs, input => input == text);
          const longer = n >= cfg.minCharsLearned ? sum(inputs, input => input != text && input.startsWith(text)) : 0;
          const titleMatch = (c.title || "").toLowerCase().startsWith(text);
          const hostMatch = !!c.root && noWww(c.host).startsWith(text);
          const habit = n >= cfg.minChars && (titleMatch || hostMatch) &&
            c.visits >= cfg.minVisits && c.days >= cfg.minDays;
          return {
            c, exact, picks: exact + longer, titleMatch, hostMatch, habit,
            habitUses: habit ? Math.min(c.days, cfg.daysCap) / cfg.daysPerUse : 0,
            site: noWww(c.host),
          };
        });

      // Candidates grouped by site: the page picked most (then the most visited)
      // stands for it, its uses are all picks of the site plus the best habit.
      const sites = new Map();
      for (const e of evidence) {
        if (!sites.has(e.site)) {
          sites.set(e.site, []);
        }
        sites.get(e.site).push(e);
      }
      const best = (list, key) => list.reduce((a, b) => (key(b) > key(a) ? b : a));
      const scored = [...sites.values()].map(list => {
        const page = best(list, e => e.picks * 1e9 + e.c.visits);
        const picks = list.reduce((t, e) => t + e.picks, 0);
        return {
          page, exact: Math.max(...list.map(e => e.exact)),
          picks, uses: picks + Math.max(...list.map(e => e.habitUses)),
          eligible: list.some(e => e.habit) || picks >= cfg.prefixPicks,
        };
      });

      const exact = scored.filter(s => s.exact >= cfg.threshold).sort((a, b) => b.exact - a.exact);
      let winner = null;
      let reason = null;
      if (exact.length) {
        if (exact.length > 1 && exact[1].exact * cfg.exactRatio > exact[0].exact) {
          return null;
        }
        winner = exact[0];
        reason = "exact";
        winner.page = best(sites.get(winner.page.site), e => e.exact * 1e9 + e.c.visits);
      } else {
        const eligible = scored.filter(s => s.eligible).sort((a, b) => b.uses - a.uses);
        if (!eligible.length) {
          return null;
        }
        winner = eligible[0];
        const rival = Math.max(0, ...scored.filter(s => s !== winner).map(s => s.uses));
        if (winner.uses < cfg.ratio * rival) {
          return null;
        }
        reason = winner.page.picks >= cfg.prefixPicks || !winner.page.habit ? "learned" : "habit";
      }

      // What can follow the typed text. When the site's host starts with it, the
      // address, as Chrome and Firefox's own autofill do from the first letter, so
      // that typing on changes nothing; the host alone if the address is too long.
      // Else the title (if short), else the most used text typed before for this page.
      const { c, titleMatch } = winner.page;
      const host = noWww(c.host);
      const address = c.url.replace(/^[a-z][a-z0-9+.-]*:\/\/(?:www\.)?/i, "");
      const fromAddress = !host.startsWith(text) ? null
        : address.length <= cfg.maxTitle ? address : host + "/";
      const learned = (c.inputs || [])
        .filter(([input]) => input.toLowerCase().startsWith(text) && input.length > n)
        .sort((a, b) => b[1] - a[1] || a[0].length - b[0].length)[0];
      const completion = fromAddress || (titleMatch && c.title.length <= cfg.maxTitle ? c.title
        : learned ? learned[0] : null);
      return { url: c.url, title: c.title, text: completion, reason };
    };
    // </matcher>

    // Option values, from the profile's user.js (set by the installer from the config).
    const option = name =>
      Number(Services.prefs.getStringPref(`firefox-custom.learned-top-result.${name}`));
    const THRESHOLD = option("threshold");
    const CFG = {
      threshold: THRESHOLD,
      minChars: option("min_chars"),
      minCharsLearned: 2,
      minVisits: option("min_visits"),
      minDays: option("min_days"),
      prefixPicks: option("prefix_picks"),
      ratio: option("ratio"),
      exactRatio: 1.5,
      daysPerUse: 4,
      daysCap: 30,
      maxIdleDays: 365,
      maxTitle: 60,
    };

    // The pages the typed text may stand for, with what history says of them.
    const DAY = 86400000000; // a day in microseconds, the unit of visit dates
    const NOT_BLOCKED = `
      AND (o.block_until_ms IS NULL OR o.block_until_ms <= :now
        OR fixup_url(h.url) != fixup_url(o.host) || '/')
      AND (o.block_pages_until_ms IS NULL OR o.block_pages_until_ms <= :now
        OR fixup_url(h.url) = fixup_url(o.host) || '/')`;
    const PAGE_COLUMNS = `
      h.url AS url, h.title AS title, o.host AS host,
      fixup_url(h.url) = fixup_url(o.host) || '/' AS root,
      h.visit_count AS visits, h.last_visit_date AS last,
      (SELECT COUNT(DISTINCT v.visit_date / ${DAY}) FROM moz_historyvisits v
       WHERE v.place_id = h.id) AS days`;
    const candidatesFor = async typed => {
      const conn = await PlacesUtils.promiseLargeCacheDBConnection();
      const now = Date.now();
      const byUrl = new Map();
      const add = (row, extra = {}) => {
        const url = row.getResultByName("url");
        if (!byUrl.has(url)) {
          const last = row.getResultByName("last");
          byUrl.set(url, {
            url, title: row.getResultByName("title") || "", host: row.getResultByName("host"),
            root: !!row.getResultByName("root"), visits: row.getResultByName("visits"),
            days: row.getResultByName("days"),
            idleDays: last ? (now * 1000 - last) / DAY : null, inputs: [],
          });
        }
        return Object.assign(byUrl.get(url), extra);
      };
      // Pages picked for this text, or for a text that starts with it.
      for (const row of await conn.executeCached(
        `SELECT ${PAGE_COLUMNS}, i.input AS input, i.use_count AS use
         FROM moz_inputhistory i JOIN moz_places h ON h.id = i.place_id
         JOIN moz_origins o ON o.id = h.origin_id
         WHERE i.input BETWEEN :typed AND :typed || X'FFFF'
           AND h.visit_count > 0 AND h.hidden = 0 ${NOT_BLOCKED}
         ORDER BY i.use_count DESC LIMIT 60`, { typed, now })) {
        add(row).inputs.push([row.getResultByName("input"), row.getResultByName("use")]);
      }
      // Pages whose title starts with it.
      if (typed.length >= CFG.minChars) {
        for (const row of await conn.executeCached(
          `SELECT ${PAGE_COLUMNS}
           FROM moz_places h JOIN moz_origins o ON o.id = h.origin_id
           WHERE h.visit_count >= :visits AND h.hidden = 0
             AND h.title COLLATE NOCASE BETWEEN :typed AND :typed || X'FFFF' ${NOT_BLOCKED}
           ORDER BY h.visit_count DESC LIMIT 10`, { typed, visits: CFG.minVisits, now })) {
          add(row);
        }
        // Home pages of the sites whose host starts with it, as Firefox's own
        // autofill, but ranked by how the site is used and not by frecency.
        for (const row of await conn.executeCached(
          `SELECT o.prefix || o.host || '/' AS url, o.host AS host, 1 AS root,
             (SELECT title FROM moz_places h WHERE h.url_hash = hash(o.prefix || o.host || '/')
              AND h.url = o.prefix || o.host || '/') AS title,
             (SELECT SUM(visit_count) FROM moz_places h WHERE h.origin_id = o.id) AS visits,
             (SELECT MAX(last_visit_date) FROM moz_places h WHERE h.origin_id = o.id) AS last,
             (SELECT COUNT(DISTINCT v.visit_date / ${DAY}) FROM moz_historyvisits v
              JOIN moz_places h ON h.id = v.place_id WHERE h.origin_id = o.id) AS days
           FROM moz_origins o
           WHERE o.prefix NOT IN ('about:', 'place:', 'file:', 'moz-extension:')
             AND (o.host BETWEEN :typed AND :typed || X'FFFF'
               OR o.host BETWEEN 'www.' || :typed AND 'www.' || :typed || X'FFFF')
             AND (o.block_until_ms IS NULL OR o.block_until_ms <= :now)
           ORDER BY visits DESC LIMIT 10`, { typed, now })) {
          const home = add(row);
          // The site's figures are the home page's.
          home.visits = Math.max(home.visits, row.getResultByName("visits") || 0);
          home.days = Math.max(home.days, row.getResultByName("days") || 0);
        }
      }
      return [...byUrl.values()];
    };

    const pageFor = async typed => {
      const text = typed.trim().toLowerCase();
      return chooseCompletion(text, await candidatesFor(text), CFG);
    };

    // One decision per query, shared with the Firefox providers below.
    const decisions = new WeakMap();
    const decide = context => {
      if (!decisions.has(context)) {
        decisions.set(context, (async () => {
          const typed = context.trimmedSearchString.toLowerCase();
          // Deleting, pasting, undoing (and typing again after a deletion, see
          // below): no completion, and the search stays on top.
          if (context.searchMode || !typed || !context.allowAutofill) {
            return null;
          }
          // A site shortcut for the same text comes first.
          const shortcuts = manager.providers.find(p => p.name == "SiteShortcuts");
          if (shortcuts && await shortcuts.isActive(context)) {
            return null;
          }
          return pageFor(context.trimmedSearchString);
        })().catch(ex => {
          Components.utils.reportError(ex);
          return null;
        }));
      }
      return decisions.get(context);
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
        const hit = await decide(context);
        if (!hit) {
          return false;
        }
        this.#hits.set(context, hit);
        return true;
      }

      startQuery(context, addCallback) {
        const { url, title, text } = this.#hits.get(context);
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
        const complete = text && Services.prefs.getBoolPref("browser.urlbar.autoFill", true) &&
          text.toLowerCase().startsWith(typed.toLowerCase());
        const value = complete ? typed + text.slice(typed.length) : typed;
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

    // Firefox's own address autofill and history-URL providers answer for the same
    // text in the same result group, and the first answer wins: when there is a
    // decision here, they stay out of that query.
    for (const other of manager.providers) {
      if (["UrlbarProviderAutofill", "UrlbarProviderHistoryUrlHeuristic"].includes(other.name)) {
        const isActive = other.isActive.bind(other);
        other.isActive = async (context, ...rest) =>
          await decide(context) ? false : isActive(context, ...rest);
      }
    }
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
          !result.autofill || value != result.autofill.value) {
        return hide();
      }
      const address = result.payload.url.replace(/^[a-z][a-z0-9+.-]*:\/\/(?:www\.)?/i, "");
      // The field already shows the domain when it was completed with the address.
      const domain = address.split(/[/?#]/)[0];
      if (value.toLowerCase().startsWith(domain.toLowerCase())) {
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

  // Once the user deletes text, nothing completes again until the field is
  // emptied or left, so typing on keeps the search on top. Firefox (like Chrome)
  // completes again at the next typed character; its own check is the place to
  // say no. The forgiving-delete feature keeps that behaviour.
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
      if (!Services.prefs.getBoolPref("firefox-custom.forgiving-delete.enabled", false)) {
        stopCompletingAfterDeletion(win);
      }
    } catch (ex) {
      Components.utils.reportError(ex);
    }
  }, "browser-delayed-startup-finished");
} catch (ex) {
  Components.utils.reportError(ex);
}
