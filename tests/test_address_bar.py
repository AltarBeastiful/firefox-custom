import shutil
import subprocess
import tomllib

from tests.harness import ROOT, CliTestCase

# The values of the chrome-parity preset, for configs that do not extend it.
LEARNED = tomllib.loads((ROOT / "firefox_custom" / "presets" / "chrome-parity.toml")
                        .read_text(encoding="utf-8"))["options"]["learned-top-result"]


def learned_options(**changed) -> str:
    values = {**LEARNED, **changed}
    return "[options.learned-top-result]\n" + "".join(f"{k} = {v}\n" for k, v in values.items())


class AddressBarBase(CliTestCase):
    def install(self, **features):
        body = "".join(f"{k} = {str(v).lower()}\n" for k, v in features.items())
        if features.get("learned-top-result"):
            body += learned_options()
        cfg = self.sandbox.write("config.toml", f"[features]\n{body}")
        return self.sandbox.run(
            "install", "--config", str(cfg), "--profile", str(self.sandbox.profile),
            "--install-dir", str(self.sandbox.install_dir))

    def text(self, path):
        return path.read_text(encoding="utf-8") if path.exists() else ""

    @property
    def css(self):
        return self.text(self.sandbox.profile / "chrome" / "userChrome.css")

    @property
    def cfg(self):
        return self.text(self.sandbox.install_dir / "mozilla.cfg")

    @property
    def user_js(self):
        return self.text(self.sandbox.profile / "user.js")


class AddressBarTests(AddressBarBase):
    def test_favicon_installs_script_and_css_without_urlbar_prefs(self):
        result = self.install(**{"address-bar-favicon": True})
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("page-icon:", self.cfg)
        self.assertIn("feature: address-bar-favicon", self.cfg)
        self.assertIn(".searchmode-switcher", self.css)
        self.assertIn("toolkit.legacyUserProfileCustomizations.stylesheets", self.user_js)
        self.assertNotIn("browser.urlbar", self.user_js)

    def test_favicon_script_keeps_icon_until_page_commits(self):
        self.install(**{"address-bar-favicon": True})
        # Enter or a row click starts the navigation; the icon stays while
        # pageproxystate is "invalid" and is dropped once it turns "valid".
        for needle in ('"pageproxystate"', 'e.key == "Enter"', '"mouseup"', '"focus"'):
            self.assertIn(needle, self.cfg)

    def test_favicon_of_a_redirecting_url_comes_from_its_destination(self):
        self.install(**{"address-bar-favicon": True})
        for needle in ("getFaviconForPage", "moz_historyvisits", "visit_type IN (5, 6)",
                       "ORDER BY v.visit_date DESC", "origin_id",
                       ".urlbarView-favicon"):
            self.assertIn(needle, self.cfg)

    def test_urlbar_tweaks_install_only_prefs(self):
        result = self.install(**{"urlbar-tweaks": True})
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn('user_pref("browser.urlbar.autoFill.adaptiveHistory.enabled", true);', self.user_js)
        self.assertIn('user_pref("browser.urlbar.showSearchSuggestionsFirst", false);', self.user_js)
        self.assertIn('user_pref("browser.urlbar.suggest.trending", false);', self.user_js)
        self.assertEqual("", self.cfg)
        self.assertNotIn(".searchmode-switcher", self.css)

    def test_each_toggles_independently(self):
        self.install(**{"address-bar-favicon": True, "urlbar-tweaks": True})
        result = self.install(**{"address-bar-favicon": False, "urlbar-tweaks": True})
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertNotIn(".searchmode-switcher", self.css)
        self.assertIn("browser.urlbar.suggest.trending", self.user_js)
        result = self.install(**{"address-bar-favicon": True, "urlbar-tweaks": False})
        self.assertIn("page-icon:", self.cfg)
        self.assertNotIn("browser.urlbar", self.user_js)

    def test_both_are_in_chrome_parity_preset(self):
        cfg = self.sandbox.write("config.toml", 'extends = "chrome-parity"\n')
        result = self.sandbox.run(
            "install", "--config", str(cfg), "--profile", str(self.sandbox.profile),
            "--install-dir", str(self.sandbox.install_dir))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("page-icon:", self.cfg)
        self.assertIn("browser.urlbar.suggest.trending", self.user_js)

    def test_tested_version_mismatch_warns_for_both(self):
        cfg = self.sandbox.write(
            "config.toml", "[features]\naddress-bar-favicon = true\nurlbar-tweaks = true\n")
        result = self.sandbox.run(
            "install", "--config", str(cfg), "--profile", str(self.sandbox.profile),
            "--install-dir", str(self.sandbox.install_dir), "--firefox-version", "99.0")
        self.assertIn("feature address-bar-favicon was tested on Firefox 161-162", result.stderr)
        self.assertIn("feature urlbar-tweaks was tested on Firefox 161-162", result.stderr)

    def test_generated_autoconfig_passes_node_syntax_check(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        self.install(**{"address-bar-favicon": True})
        js = self.sandbox.write("check/mozilla.js", self.cfg)
        check = subprocess.run([node, "--check", str(js)], capture_output=True, text=True)
        self.assertEqual(0, check.returncode, check.stderr)


class LatestFaviconTests(AddressBarBase):
    def test_late_web_icons_are_saved_but_not_drawn_ones(self):
        result = self.install(**{"latest-favicon": True})
        self.assertEqual(0, result.returncode, result.stderr)
        for needle in ("LinkHandlerParent", "/^https?:/.test(data.originalURL)",
                       "noStoreIcon", "expireFaviconsForPage", "setFaviconForPage",
                       "browser.mIconURL", 'setRef("")'):
            self.assertIn(needle, self.cfg)


class SiteShortcutsTests(AddressBarBase):
    def test_termless_search_engines_are_accepted_and_used(self):
        result = self.install(**{"site-shortcuts": True})
        self.assertEqual(0, result.returncode, result.stderr)
        # The add-engine dialog's URL field no longer demands %s ...
        for needle in ("addEngine.xhtml", "engineUrl", "setCustomValidity", "isComposing"):
            self.assertIn(needle, self.cfg)
        # ... and aliases of engines whose URL ignores the terms open it on Enter.
        for needle in ("getEngines", "browser-search-engine-modified", "aliases", "openTrustedLinkIn"):
            self.assertIn(needle, self.cfg)

    def test_keyword_becomes_the_top_result_with_its_favicon(self):
        self.install(**{"site-shortcuts": True})
        # A heuristic provider registered first, answering without waiting
        # (results are ordered by arrival), with the page icon in the payload.
        for needle in ("getInstanceForSap", "UrlbarProvider", "HEURISTIC",
                       "manager.providers.unshift", "getIconForUrl",
                       "TAB_SWITCH", "getOpenTabUrls",
                       "UrlbarProviderGlobalActions", "UrlbarProviderTabToSearch"):
            self.assertIn(needle, self.cfg)

    def test_search_service_comes_from_its_module_not_services_search(self):
        # Services.search does not exist in Firefox 161 (checked in a real profile).
        self.install(**{"site-shortcuts": True})
        self.assertIn("moz-src:///toolkit/components/search/SearchService.sys.mjs", self.cfg)
        self.assertNotIn("Services.search", self.cfg.replace("There is no Services.search", ""))


class LearnedTopResultTests(AddressBarBase):
    def test_learned_input_or_habit_completes_inline_as_the_top_result(self):
        result = self.install(**{"learned-top-result": True})
        self.assertEqual(0, result.returncode, result.stderr)
        # The page the typed text most plausibly stands for answers first: from the
        # texts typed before (exactly, or the start of a longer one) and from
        # habits (visits over several days, title or host starting with the text),
        # gathered from the profile, and decided by a pure function (tested on
        # tests/matching/cases.json) ...
        for needle in ("moz_inputhistory", "i.input BETWEEN :typed", "chooseCompletion",
                       "title COLLATE NOCASE BETWEEN", "COUNT(DISTINCT v.visit_date",
                       "o.host BETWEEN", "threshold: THRESHOLD", 'const THRESHOLD = option("threshold");',
                       'minChars: option("min_chars")', 'minVisits: option("min_visits")',
                       'minDays: option("min_days")', 'prefixPicks: option("prefix_picks")',
                       'ratio: option("ratio")', "firefox-custom.learned-top-result.${name}",
                       "manager.providers.unshift", "heuristic: true",
                       "TAB_SWITCH", "getOpenTabUrls"):
            self.assertIn(needle, self.cfg)
        # ... completed inline with the text, selected, as "title - domain" (no
        # "Visit"), and recorded by Firefox itself as input history ...
        for needle in ("autofill: {", "selectionStart: typed.length", 'type: "adaptive_url"',
                       "adaptiveHistoryInput", "noVisitAction: true"):
            self.assertIn(needle, self.cfg)
        # ... not completing while the user deletes or pastes (allowAutofill), and
        # honouring the blocks Firefox sets when completions are backspaced away ...
        for needle in ("context.allowAutofill", "block_pages_until_ms", "block_until_ms"):
            self.assertIn(needle, self.cfg)
        # ... and nothing completes again after a deletion, until the field is
        # emptied or left (Firefox's own domain autofill included) ...
        for needle in ("stopCompletingAfterDeletion", "_maybeAutofillPlaceholder", "beforeinput",
                       "field.selectionEnd == field.value.length",
                       "!context.allowAutofill"):
            self.assertIn(needle, self.cfg)
        # ... with the address shown after the completed text in the field, as a
        # display-only hint (the field text stays what Enter opens) ...
        for needle in ("addAddressHint", "onQueryResults", "measureText", "pointerEvents", "#8ab4f8"):
            self.assertIn(needle, self.cfg)
        # ... site shortcuts come first ...
        self.assertIn('"SiteShortcuts"', self.cfg)
        # ... with the default search kept right below (Firefox drops its own) ...
        for needle in ("getDefaultEngine", "suggestedIndex: 1", "RESULT_TYPE.SEARCH"):
            self.assertIn(needle, self.cfg)
        # ... and a switch to an open tab (not recorded by Firefox) is recorded here.
        for needle in ("onEngagement", "addToInputHistory"):
            self.assertIn(needle, self.cfg)

    def test_threshold_option_is_a_pref_the_script_reads(self):
        cfg = self.sandbox.write("config.toml", "[features]\nlearned-top-result = true\n" + learned_options(threshold=3))
        result = self.sandbox.run("install", "--config", str(cfg), "--profile", str(self.sandbox.profile),
                                  "--install-dir", str(self.sandbox.install_dir))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn('user_pref("firefox-custom.learned-top-result.threshold", "3");', self.user_js)

    def test_script_is_valid_javascript(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        self.install(**{"learned-top-result": True})
        js = self.sandbox.write("check/mozilla.js", self.cfg)
        check = subprocess.run([node, "--check", str(js)], capture_output=True, text=True)
        self.assertEqual(0, check.returncode, check.stderr)


class ForgivingDeleteTests(AddressBarBase):
    SWITCH = 'user_pref("firefox-custom.forgiving-delete.enabled", %s);'

    def test_deletions_never_block_and_learned_top_result_completes_again(self):
        result = self.install(**{"forgiving-delete": True, "learned-top-result": True})
        self.assertEqual(0, result.returncode, result.stderr)
        # Set on the default branch: nothing stays behind once the feature is off.
        for needle in ("getDefaultBranch", "autoFill.backspaceThreshold",
                       'getBoolPref("firefox-custom.forgiving-delete.enabled", false)'):
            self.assertIn(needle, self.cfg)
        self.assertNotIn("backspaceThreshold", self.user_js)
        self.assertIn(self.SWITCH % "true", self.user_js)
        self.install(**{"forgiving-delete": False, "learned-top-result": True})
        self.assertIn(self.SWITCH % "false", self.user_js)

    def test_it_is_opt_in(self):
        cfg = self.sandbox.write("config.toml", 'extends = "chrome-parity"\n')
        self.sandbox.run(
            "install", "--config", str(cfg), "--profile", str(self.sandbox.profile),
            "--install-dir", str(self.sandbox.install_dir))
        self.assertNotIn("forgiving-delete.enabled\", true", self.user_js)


class UrlbarResultsStyleTests(AddressBarBase):
    def test_rows_have_no_history_or_tab_badge(self):
        self.install(**{"urlbar-results-style": True})
        for needle in (".urlbarView-type-icon", "display: none", "mask-image: none"):
            self.assertIn(needle, self.css)
