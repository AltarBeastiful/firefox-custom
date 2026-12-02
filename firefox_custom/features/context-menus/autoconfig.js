// Chrome-like "Translate Page" in the page context menu, when nothing is
// selected. It opens Firefox's own translation panel.

try {
  const { TranslationsParent } = ChromeUtils.importESModule(
    "resource://gre/actors/TranslationsParent.sys.mjs"
  );

  const addItem = win => {
    const doc = win.document;
    const popup = doc.getElementById("contentAreaContextMenu");
    // Right after "Send Page to Device", before the add-on entries.
    const next = doc.getElementById("context-media-eme-separator");
    if (!popup || !next) {
      return;
    }

    const separator = doc.createXULElement("menuseparator");
    separator.id = "context-sep-translate-page";
    const item = doc.createXULElement("menuitem");
    item.id = "context-translate-page";
    // Same label as the entry in the application menu, in Firefox's language.
    doc.l10n.setAttributes(item, "appmenuitem-translate");
    separator.hidden = item.hidden = true;
    next.before(separator, item);

    item.addEventListener("command", event => {
      win.FullPageTranslationsPanel.open(event);
    });

    // Added after Firefox's own listener, so gContextMenu is already set.
    popup.addEventListener("popupshowing", event => {
      if (event.target != popup) {
        return;
      }
      let show = false;
      try {
        const menu = win.gContextMenu;
        show =
          TranslationsParent.AIFeature.isEnabled &&
          TranslationsParent.getIsTranslationsEngineSupported() &&
          !(
            menu.isContentSelected ||
            menu.onTextInput ||
            menu.onLink ||
            menu.onImage ||
            menu.onCanvas ||
            menu.onVideo ||
            menu.onAudio
          ) &&
          !TranslationsParent.isFullPageTranslationsRestrictedForPage(
            menu.browser
          );
      } catch (ex) {
        Components.utils.reportError(ex);
      }
      separator.hidden = item.hidden = !show;
    });
  };

  // Fires once for every new browser window.
  Services.obs.addObserver(win => {
    try {
      addItem(win);
    } catch (ex) {
      Components.utils.reportError(ex);
    }
  }, "browser-delayed-startup-finished");
} catch (ex) {
  Components.utils.reportError(ex);
}
