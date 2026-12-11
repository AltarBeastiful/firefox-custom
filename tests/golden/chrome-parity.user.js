// BEGIN firefox-custom (managed block, do not edit)
// feature: alt-no-menu
user_pref("ui.key.menuAccessKeyFocuses", false);
// feature: restore-session
user_pref("browser.startup.page", 3);
// feature: web-apps
user_pref("browser.taskbarTabs.enabled", true);
// feature: clean-new-tab
user_pref("browser.newtabpage.activity-stream.feeds.topsites", false);
user_pref("browser.newtabpage.activity-stream.feeds.section.topstories", false);
user_pref("browser.newtabpage.activity-stream.widgets.weather.enabled", false);
user_pref("browser.newtabpage.activity-stream.widgets.sportsWidget.enabled", false);
// feature: pinned-tab-width
// option: width = larger
user_pref("browser.tabs.tabMinWidth", 50);
// feature: context-menus
// feature: address-bar-favicon
// feature: latest-favicon
// feature: urlbar-tweaks
user_pref("browser.urlbar.autoFill.adaptiveHistory.enabled", true);
user_pref("browser.urlbar.showSearchSuggestionsFirst", false);
user_pref("browser.urlbar.suggest.trending", false);
// feature: tab-sound-indicator
// feature: hide-autoplay-icon
// feature: pinned-tab-close
// feature: site-shortcuts
// feature: learned-top-result
// option: threshold = 2
// option: min_chars = 3
// option: min_visits = 10
// option: min_days = 3
// option: prefix_picks = 3
// option: ratio = 2
// feature: gamma22-colors
user_pref("gfx.color_management.mode", 1);
user_pref("gfx.color_management.display_profile", "{DATA_DIR}/icc/srgb-gamma22-firefox.icc");
user_pref("gfx.color_management.enablev4", false);
user_pref("gfx.wayland.color-management", true);
// feature: toolbar-separator
// feature: urlbar-results-style
user_pref("toolkit.legacyUserProfileCustomizations.stylesheets", true);
// END firefox-custom
