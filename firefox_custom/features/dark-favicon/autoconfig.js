// Sites such as GitHub declare their icon for light backgrounds and swap in the
// "-dark" one from a script. Firefox shows it on the tab but saves no icon set
// after the page has loaded (badges, status icons), so the address bar,
// bookmarks and history keep the light one. This saves that swap, and only it.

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
      if (name == "Link:LoadingIcon" && data.isTabIcon) {
        // The first one is the page's own. Its load may be cancelled by the
        // swap, so it is noted when it starts.
        this.declaredTabIcon ??= data.originalURL;
      } else if (name == "Link:SetIcon" && data.isTabIcon && !data.canStoreIcon &&
          data.originalURL != this.declaredTabIcon &&
          data.originalURL.replace(/-dark(\.\w+)$/, "$1") == this.declaredTabIcon) {
        // Expired first, so that the dark icon replaces the light one.
        PlacesUtils.favicons
          .expireFaviconsForPage(this.manager.documentURI)
          .catch(Components.utils.reportError);
        data.canStoreIcon = true;
      }
    } catch (ex) {
      Components.utils.reportError(ex);
    }
    return receive.call(this, message);
  };
} catch (ex) {
  Components.utils.reportError(ex);
}
