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

  const receive = LinkHandlerParent.prototype.receiveMessage;
  LinkHandlerParent.prototype.receiveMessage = function (message) {
    try {
      const { name, data } = message;
      if (name == "Link:SetIcon" && data.isTabIcon && /^https?:/.test(data.originalURL)) {
        if (data.beforePageShow) {
          // Refused at load time: the icon is served with "no-store", so
          // later ones of this page are left alone too.
          this.noStoreIcon = !data.canStoreIcon;
        } else if (!data.canStoreIcon && !this.noStoreIcon) {
          // Expired first, so that the new icon replaces the saved one.
          PlacesUtils.favicons
            .expireFaviconsForPage(this.manager.documentURI)
            .catch(Components.utils.reportError);
          data.canStoreIcon = true;
        }
      }
    } catch (ex) {
      Components.utils.reportError(ex);
    }
    return receive.call(this, message);
  };
} catch (ex) {
  Components.utils.reportError(ex);
}
