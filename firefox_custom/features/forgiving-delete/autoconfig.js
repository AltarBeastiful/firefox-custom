// Forgiving delete, as Chrome's address bar: deleting a completion only affects
// that edit. Firefox also counts it, and after the third time stops completing
// the site for two days (autoFill.backspaceThreshold).
// The threshold is set on the default branch, so it is gone once the feature is
// off. Blocks already set stay until they expire or the page is picked.
try {
  Services.prefs.getDefaultBranch("")
    .setIntPref("browser.urlbar.autoFill.backspaceThreshold", 2147483647);
} catch (ex) {
  Components.utils.reportError(ex);
}
