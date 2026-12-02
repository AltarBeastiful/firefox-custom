// Chrome-like: closing a pinned tab with the keyboard (Ctrl+W) needs a second
// press within two seconds, announced by a small toast in the middle of the
// window. Firefox would instead jump to the first unpinned tab.

try {
  const DELAY = 2000;

  const patch = win => {
    const commands = win.BrowserCommands;
    const original = commands && commands.closeTabOrWindow;
    if (!original) {
      return;
    }

    let armedTab = null;
    let armedAt = 0;

    const doc = win.document;
    const toast = doc.createElementNS("http://www.w3.org/1999/xhtml", "div");
    toast.id = "pinned-tab-close-toast";
    const icon = doc.createElementNS("http://www.w3.org/1999/xhtml", "img");
    icon.src = "chrome://browser/skin/pin.svg";
    icon.style.cssText =
      "width: 16px; height: 16px; -moz-context-properties: fill; fill: currentColor";
    const label = doc.createElementNS("http://www.w3.org/1999/xhtml", "span");
    label.textContent = "Press Ctrl+W again to close the pinned tab";
    toast.append(icon, label);
    toast.style.cssText = [
      "position: fixed",
      "top: 0",
      "left: 0",
      "z-index: 2147483647",
      "display: flex",
      "align-items: center",
      "gap: 10px",
      "padding: 10px 18px",
      "border-radius: 999px",
      "background: rgba(32, 33, 36, 0.92)",
      "color: #fff",
      "font: 14px system-ui, sans-serif",
      "box-shadow: 0 4px 16px rgba(0, 0, 0, 0.4)",
      "pointer-events: none",
      "opacity: 0",
      "transition: opacity 150ms",
    ].join(";");
    doc.documentElement.appendChild(toast);

    let hideTimer = null;
    const hide = () => {
      win.clearTimeout(hideTimer);
      toast.style.opacity = "0";
      armedTab = null;
    };
    win.gBrowser.tabContainer.addEventListener("TabSelect", hide);

    commands.closeTabOrWindow = function (event, ...args) {
      const tab = win.gBrowser && win.gBrowser.selectedTab;
      const byKeyboard =
        event && (event.ctrlKey || event.metaKey || event.altKey);
      if (
        !tab ||
        !tab.pinned ||
        !byKeyboard ||
        win.gBrowser.multiSelectedTabsCount
      ) {
        armedTab = null;
        return original.call(this, event, ...args);
      }

      const now = Date.now();
      if (armedTab === tab && now - armedAt < DELAY) {
        hide();
        win.gBrowser.removeTab(tab, { animate: true });
        return undefined;
      }
      armedTab = tab;
      armedAt = now;
      // Just under the toolbars, centered on the page.
      const page = win.gBrowser.selectedBrowser.getBoundingClientRect();
      toast.style.top = page.top + 8 + "px";
      toast.style.left = page.left + page.width / 2 + "px";
      toast.style.transform = "translateX(-50%)";
      toast.style.opacity = "1";
      win.clearTimeout(hideTimer);
      hideTimer = win.setTimeout(hide, DELAY);
      return undefined;
    };
  };

  Services.obs.addObserver(win => {
    try {
      patch(win);
    } catch (ex) {
      Components.utils.reportError(ex);
    }
  }, "browser-delayed-startup-finished");
} catch (ex) {
  Components.utils.reportError(ex);
}
