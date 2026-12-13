"""`status`: the record compared with the files on disk, and what to run about it."""
import os

from firefox_custom import system
from tests.test_layers import LayerCase

FIX = "firefox-custom install"


class StatusTests(LayerCase):
    def setUp(self):
        super().setUp()
        self.feature("a", {"autoconfig.js": "// a\n"}, root="true")
        self.feature("p", {"chrome.css": "#p {}\n"})

    def install(self, features=("a", "p"), *extra, config_extra=""):
        dirs = f'feature_dirs = ["{self.sandbox.root / "feats"}"]\n'
        return super().install(list(features), *extra, config_extra=dirs + config_extra)

    def status(self, *extra):
        result = self.cmd("status", *extra)
        self.assertEqual(0, result.returncode, result.stderr)
        return result.stdout

    def test_a_healthy_install_reports_no_problem(self):
        self.assertEqual(0, self.install().returncode)
        out = self.status()
        self.assertIn("a (root feature, running)", out)
        self.assertIn("no problems found", out)

    def test_a_missing_mozilla_cfg_is_reported_with_install_to_fix_it(self):
        self.install()
        self.cfg.unlink()
        out = self.status()
        self.assertIn("mozilla.cfg is missing", out)
        self.assertIn(FIX, out)
        self.assertIn("a (root feature, not running)", out)

    def test_a_missing_loader_is_reported(self):
        self.install()
        self.loader.unlink()
        out = self.status()
        self.assertIn("autoconfig.js is missing", out)
        self.assertIn("a (root feature, not running)", out)

    def test_scripts_that_did_not_reach_mozilla_cfg_are_reported(self):
        if os.geteuid() == 0:
            self.skipTest("running as root")
        self.sandbox.install_dir.chmod(0o555)
        self.addCleanup(self.sandbox.install_dir.chmod, 0o755)
        self.assertEqual(1, self.install().returncode)
        self.sandbox.sudo_log.unlink()   # the failed sudo step is the point of this test
        out = self.status()
        self.assertIn("did not reach", out)
        self.assertIn(FIX, out)
        self.assertIn("a (root feature, not running)", out)

    def test_a_script_from_another_version_is_reported_with_install_to_fix_it(self):
        self.install()
        self.sandbox.write("feats/a/autoconfig.js", "// a, as the next version has it\n")
        out = self.status()
        self.assertIn("the script of a", out)
        self.assertIn("differs from this version", out)
        self.assertIn(FIX, out)

    def test_a_managed_block_edited_by_hand_is_reported(self):
        self.install()
        self.css.write_text(self.css.read_text(encoding="utf-8").replace("#p {}", "#p { color: red; }"),
                            encoding="utf-8")
        out = self.status()
        self.assertIn("userChrome.css was edited by hand", out)
        self.assertIn(FIX, out)

    def test_a_managed_block_removed_by_hand_is_reported(self):
        self.install()
        (self.sandbox.profile / "user.js").unlink()
        out = self.status()
        self.assertIn("user.js was removed by hand", out)
        self.assertIn("a (root feature, not running)", out)

    def test_without_autoconfig_root_features_are_switched_off(self):
        self.install(config_extra="autoconfig = false\n")
        out = self.status()
        self.assertIn("a (root feature, switched off: autoconfig is off for this profile)", out)
        self.assertIn("no problems found", out)

    def test_snap_firefox_found_from_compatibility_ini_runs_no_root_features(self):
        self.install()
        (self.sandbox.profile / "compatibility.ini").write_text(
            "[Compatibility]\nLastPlatformDir=/snap/firefox/7000/usr/lib/firefox\n", encoding="utf-8")
        out = self.sandbox.run("status", "--profile", str(self.sandbox.profile)).stdout
        self.assertIn("a (root feature, not running)", out)
        self.assertIn("snap Firefox gets the profile features only", out)

    def test_a_script_missing_from_mozilla_cfg_is_reported(self):
        self.install()
        self.cfg.write_text(system.render_cfg([]), encoding="utf-8")
        out = self.status()
        self.assertIn("the script of a is not in", out)

    def test_a_feature_this_version_no_longer_ships_is_reported(self):
        self.install()
        (self.sandbox.root / "feats" / "a" / "autoconfig.js").unlink()
        (self.sandbox.root / "feats" / "a" / "manifest.toml").unlink()
        (self.sandbox.root / "feats" / "a").rmdir()
        out = self.status()
        self.assertIn("a is not in this version", out)
        self.assertIn("firefox-custom configure", out)

    def test_a_feature_with_an_option_this_version_added_is_reported(self):
        self.install()
        self.feature("a", {"autoconfig.js": "// a\n"}, root="true",
                     manifest_extra='[options.size]\ntype = "number"\ndescription = "S"\nmin = 1\nmax = 9\n')
        out = self.status()
        self.assertIn("a does not match this version", out)
        self.assertIn(FIX, out)
