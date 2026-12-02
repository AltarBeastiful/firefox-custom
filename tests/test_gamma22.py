import json
from pathlib import Path

from tests.harness import CliTestCase

ICC_NAME = "srgb-gamma22-firefox.icc"


class Gamma22Case(CliTestCase):
    def setUp(self):
        super().setUp()
        self.data = self.sandbox.data_dir
        self.icc = self.data / "icc" / ICC_NAME

    def install(self, body="[features]\ngamma22-colors = true\n", *extra):
        cfg = self.sandbox.write("config.toml", body)
        return self.sandbox.run(
            "install", "--config", str(cfg), "--profile", str(self.sandbox.profile),
            "--install-dir", str(self.sandbox.install_dir), *extra)

    def uninstall(self):
        return self.sandbox.run("uninstall", "--profile", str(self.sandbox.profile))

    @property
    def user_js(self):
        p = self.sandbox.profile / "user.js"
        return p.read_text(encoding="utf-8") if p.exists() else ""


class Gamma22Tests(Gamma22Case):
    def test_install_generates_profile_and_points_prefs_at_it(self):
        r = self.install()
        self.assertEqual(0, r.returncode, r.stderr)
        data = self.icc.read_bytes()
        self.assertEqual(b"acsp", data[36:40])
        self.assertEqual(b"mntr", data[12:16])
        self.assertEqual(len(data), int.from_bytes(data[0:4], "big"))
        self.assertIn(f'user_pref("gfx.color_management.display_profile", {json.dumps(str(self.icc))});',
                      self.user_js)
        for line in ('user_pref("gfx.color_management.mode", 1);',
                     'user_pref("gfx.color_management.enablev4", false);',
                     'user_pref("gfx.wayland.color-management", true);'):
            self.assertIn(line, self.user_js)
        self.assertNotIn("/home/remi", self.user_js)

    def test_xdg_data_home_is_honoured_without_override(self):
        del self.sandbox.env["FIREFOX_CUSTOM_DATA_DIR"]
        xdg = self.sandbox.root / "xdg"
        self.sandbox.env["XDG_DATA_HOME"] = str(xdg)
        self.assertEqual(0, self.install().returncode)
        self.assertTrue((xdg / "icc" / ICC_NAME).is_file())

    def test_skipped_with_note_on_other_platforms(self):
        self.sandbox.env["FIREFOX_CUSTOM_PLATFORM"] = "macos"
        r = self.install()
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn("skipped feature gamma22-colors", r.stdout)
        self.assertFalse(self.icc.exists())
        self.assertNotIn("color_management", self.user_js)

    def test_uninstall_removes_asset_and_prefs(self):
        self.install()
        r = self.uninstall()
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertFalse(self.icc.exists())
        self.assertNotIn("color_management", self.user_js)

    def test_disabling_feature_removes_asset(self):
        self.install()
        self.install("[features]\ngamma22-colors = false\n")
        self.assertFalse(self.icc.exists())

    def test_reinstall_is_stable_and_foreign_file_is_backed_up(self):
        self.icc.parent.mkdir(parents=True)
        self.icc.write_bytes(b"someone else's profile")
        self.assertEqual(0, self.install().returncode)
        first = self.icc.read_bytes()
        backups = list((self.sandbox.profile / "firefox-custom-backups").rglob(ICC_NAME))
        self.assertEqual([b"someone else's profile"], [b.read_bytes() for b in backups])
        self.assertEqual(0, self.install().returncode)
        self.assertEqual(first, self.icc.read_bytes())
        self.assertEqual(1, len(list((self.sandbox.profile / "firefox-custom-backups").rglob(ICC_NAME))))

    def test_uninstall_restores_the_foreign_file_it_replaced(self):
        self.icc.parent.mkdir(parents=True)
        self.icc.write_bytes(b"someone else's profile")
        self.install()
        self.assertEqual(0, self.uninstall().returncode)
        self.assertEqual(b"someone else's profile", self.icc.read_bytes())

    def test_disabling_feature_restores_the_foreign_file_too(self):
        self.icc.parent.mkdir(parents=True)
        self.icc.write_bytes(b"someone else's profile")
        self.install()
        self.install("[features]\ngamma22-colors = false\n")
        self.assertEqual(b"someone else's profile", self.icc.read_bytes())

    def test_part_of_chrome_parity(self):
        self.assertEqual(0, self.install('extends = "chrome-parity"\n').returncode)
        self.assertTrue(self.icc.is_file())
