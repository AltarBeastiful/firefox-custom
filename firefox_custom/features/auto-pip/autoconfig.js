// Auto Picture-in-Picture on the sites you allow, as Chrome does for a video
// you leave. Firefox's own setting (on while this feature is on) pops a video
// out of any site when its tab is hidden; here the message that triggers it is
// dropped unless the tab's site (registrable domain) is allowed. Allowed sites
// are permissions of a custom type, so they are kept per profile, and a private
// window's choices are not written to disk. Fails closed: if the veto cannot be
// installed, the Firefox setting is turned off for the session.

const PERM = "firefox-custom-auto-pip";
const GLOBAL_PREF =
  "media.videocontrols.picture-in-picture.enable-when-switching-tabs.enabled";
const LABEL = "Auto picture-in-picture on ";

const failClosed = ex => {
  Components.utils.reportError(ex);
  try {
    Services.prefs.setBoolPref(GLOBAL_PREF, false);
  } catch (e) {
    Components.utils.reportError(e);
  }
};

try {
  // The registrable domain of a browser's page, or null (about: pages, IPs,
  // single-label hosts).
  const siteOf = browser => {
    try {
      const uri = browser.currentURI;
      if (!uri.schemeIs("http") && !uri.schemeIs("https")) {
        return null;
      }
      return Services.eTLD.getBaseDomain(uri) || null;
    } catch (ex) {
      return null;
    }
  };

  // Always https://<domain>, so that http and https pages share one entry. The
  // private flag keeps a private window's changes in memory.
  const principalOf = (site, browser) =>
    Services.scriptSecurityManager.createContentPrincipal(
      Services.io.newURI("https://" + site),
      { privateBrowsingId: browser.contentPrincipal.privateBrowsingId }
    );

  // Firefox's own count of videos the page could pop out (the one behind the
  // Picture-in-Picture button in the address bar).
  const hasVideo = browser => {
    const { PictureInPicture } = ChromeUtils.importESModule(
      "moz-src:///toolkit/components/pictureinpicture/PictureInPicture.sys.mjs"
    );
    return PictureInPicture.getEligiblePipVideoCount(browser).totalPipCount > 0;
  };

  const isAllowed = browser => {
    const site = siteOf(browser);
    return (
      !!site &&
      Services.perms.testPermissionFromPrincipal(principalOf(site, browser), PERM) ==
        Services.perms.ALLOW_ACTION
    );
  };

  const toggle = browser => {
    const site = siteOf(browser);
    if (!site) {
      return;
    }
    const principal = principalOf(site, browser);
    if (isAllowed(browser)) {
      Services.perms.removeFromPrincipal(principal, PERM);
    } else {
      Services.perms.addFromPrincipal(
        principal,
        PERM,
        Services.perms.ALLOW_ACTION,
        Services.perms.EXPIRE_NEVER
      );
    }
  };

  // Modifiers and key of "Alt+Shift+P"; null when empty or not understood.
  const parseShortcut = text => {
    const parts = String(text || "").split("+").filter(Boolean);
    if (!parts.length) {
      return null;
    }
    const key = parts.pop();
    const mods = { ctrl: false, alt: false, shift: false, meta: false };
    for (const part of parts) {
      const name = {
        ctrl: "ctrl", alt: "alt", option: "alt", shift: "shift",
        meta: "meta", cmd: "meta",
      }[part.toLowerCase()];
      if (!name) {
        return null;
      }
      mods[name] = true;
    }
    const upper = key.toUpperCase();
    return { ...mods, code: /^\d$/.test(key) ? "Digit" + key : "Key" + upper };
  };

  let patched = false;
  const patchVeto = () => {
    if (patched) {
      return;
    }
    patched = true;
    try {
      const { PictureInPictureToggleParent } = ChromeUtils.importESModule(
        "moz-src:///toolkit/components/pictureinpicture/PictureInPicture.sys.mjs"
      );
      const original = PictureInPictureToggleParent.prototype.receiveMessage;
      if (typeof original != "function") {
        throw new Error("auto-pip: no receiveMessage to guard");
      }
      PictureInPictureToggleParent.prototype.receiveMessage = function (message) {
        if (message.name == "PictureInPicture:VideoTabHidden") {
          let allowed = false;
          try {
            const browser = message.target.browsingContext.top.embedderElement;
            allowed = !!browser && isAllowed(browser);
          } catch (ex) {
            Components.utils.reportError(ex);
          }
          if (!allowed) {
            return undefined;
          }
        }
        return original.call(this, message);
      };
    } catch (ex) {
      failClosed(ex);
    }
  };

  const shortcut = parseShortcut(
    Services.prefs.getStringPref("firefox-custom.auto-pip.shortcut", "")
  );

  const addTo = win => {
    patchVeto();
    const doc = win.document;

    // Shortcut: capture phase, before the page or Firefox's own keys see it.
    if (shortcut) {
      win.addEventListener("keydown", event => {
        if (
          event.code == shortcut.code &&
          event.ctrlKey == shortcut.ctrl &&
          event.altKey == shortcut.alt &&
          event.shiftKey == shortcut.shift &&
          event.metaKey == shortcut.meta
        ) {
          event.preventDefault();
          event.stopPropagation();
          toggle(win.gBrowser.selectedBrowser);
        }
      }, true);
    }

    // Context menu: a checkbox naming the site, on pages that have a video.
    const popup = doc.getElementById("contentAreaContextMenu");
    const next = doc.getElementById("context-media-eme-separator");
    if (!popup || !next) {
      return;
    }
    const item = doc.createXULElement("menuitem");
    item.id = "context-auto-pip";
    item.setAttribute("type", "checkbox");
    item.hidden = true;
    next.before(item);
    item.addEventListener("command", () => toggle(win.gBrowser.selectedBrowser));
    popup.addEventListener("popupshowing", event => {
      if (event.target != popup) {
        return;
      }
      try {
        const browser = win.gBrowser.selectedBrowser;
        const site = siteOf(browser);
        item.hidden = !site || !hasVideo(browser);
        if (!item.hidden) {
          item.setAttribute("label", LABEL + site);
          if (isAllowed(browser)) {
            item.setAttribute("checked", "true");
          } else {
            item.removeAttribute("checked");
          }
        }
      } catch (ex) {
        item.hidden = true;
        Components.utils.reportError(ex);
      }
    });
  };

  Services.obs.addObserver(win => {
    try {
      addTo(win);
    } catch (ex) {
      Components.utils.reportError(ex);
    }
  }, "browser-delayed-startup-finished");
} catch (ex) {
  failClosed(ex);
}
