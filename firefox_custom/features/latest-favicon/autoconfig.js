// As in Chrome, the address bar, bookmarks and history show the last favicon a
// page set. Firefox shows an icon set after the page has loaded on the tab but
// does not save it, so sites that swap in a dark-theme icon from a script
// (GitHub) keep the light one everywhere else. A badge saved this way is
// replaced when the page clears it. Icons a page draws itself (data: URLs, as
// unread counters) are still not saved.

try {
  const { LinkHandlerParent } = ChromeUtils.importESModule(
    "resource:///actors/LinkHandlerParent.sys.mjs"
  );
  const { PlacesUtils } = ChromeUtils.importESModule(
    "resource://gre/modules/PlacesUtils.sys.mjs"
  );

  const setIconFromLink = LinkHandlerParent.prototype.setIconFromLink;
  LinkHandlerParent.prototype.setIconFromLink = async function (gBrowser, browser, data) {
    // The page that set the icon, read now: its address may change while
    // Firefox decodes the image (Gmail adds "#inbox").
    const page = this.manager.documentURI;
    const web = data.isTabIcon && /^https?:/.test(data.originalURL);
    if (web && data.beforePageShow) {
      // Refused at load time: the icon is served with "no-store", so later
      // ones of this page are left alone too.
      this.noStoreIcon = !data.canStoreIcon;
    }
    const late = web && !data.beforePageShow && !this.noStoreIcon;
    // A late icon is saved below instead of by Firefox.
    await setIconFromLink.call(this, gBrowser, browser,
      late ? { ...data, canStoreIcon: false } : data);
    // What the tab now shows: the decoded image, as a data: URL.
    const image = browser.mIconURL;
    if (!late || !image?.startsWith("data:")) {
      return;
    }
    try {
      // The saved icon is expired first, so that the new one replaces it. For a
      // "#..." address Firefox also expires the icon of the page without it,
      // which is therefore noted and put back.
      const base = page.hasRef ? page.mutate().setRef("").finalize() : null;
      const kept = base && await PlacesUtils.favicons.getFaviconForPage(base);
      await PlacesUtils.favicons.expireFaviconsForPage(page);
      await PlacesUtils.favicons.setFaviconForPage(
        page,
        Services.io.newURI(data.originalURL),
        Services.io.newURI(image),
        data.expiration && PlacesUtils.toPRTime(data.expiration)
      );
      if (kept) {
        await PlacesUtils.favicons.setFaviconForPage(base, kept.uri, kept.dataURI);
      }
    } catch (ex) {
      Components.utils.reportError(ex);
    }
  };
} catch (ex) {
  Components.utils.reportError(ex);
}
