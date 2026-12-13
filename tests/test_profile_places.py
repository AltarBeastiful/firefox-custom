"""Profiles are found wherever Firefox keeps them on Linux: legacy, XDG, snap and flatpak."""
import os

from tests.harness import CliTestCase

ON = '[features]\nalt-no-menu = true\n'
ROOT_FEATURE = """id = "rooted"
title = "T"
description = "D"
category = "tabs"
platforms = ["linux"]
root = true
tested_versions = ["161.0"]
requires = []
conflicts = []
"""
PROFILES_INI = """[Profile0]
Name={name}
IsRelative=1
Path={folder}
Default=1

[General]
StartWithLastProfile=1
Version=2
"""


class PlacesCase(CliTestCase):
    def place(self, relative, name="default-release", folder="abc.default-release", platform_dir=None):
        """A profiles.ini under HOME/`relative` with one profile; returns the profile folder."""
        root = self.sandbox.home / relative
        profile = root / folder
        profile.mkdir(parents=True)
        (root / "profiles.ini").write_text(PROFILES_INI.format(name=name, folder=folder), encoding="utf-8")
        if platform_dir:
            (profile / "compatibility.ini").write_text(
                f"[Compatibility]\nLastPlatformDir={platform_dir}\n", encoding="utf-8")
        return profile

    def install(self, *extra, config=ON, stdin=None):
        cfg = self.sandbox.write("config.toml", config)
        return self.sandbox.run("install", "--config", str(cfg), *extra, stdin=stdin)

    def customized(self, profile):
        return (profile / "user.js").exists()


class FindingTests(PlacesCase):
    def test_an_xdg_profile_installs_without_firefox_dir(self):
        profile = self.place(".config/mozilla/firefox")
        r = self.install()
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertTrue(self.customized(profile))

    def test_snap_and_flatpak_profiles_are_found(self):
        for place in ("snap/firefox/common/.mozilla/firefox", ".var/app/org.mozilla.firefox/.mozilla/firefox",
                      ".var/app/org.mozilla.firefox/config/mozilla/firefox"):
            with self.subTest(place=place):
                profile = self.place(place, folder=place.replace("/", "_"))
                r = self.install()
                self.assertEqual(0, r.returncode, r.stderr)
                self.assertTrue(self.customized(profile))
                self.sandbox.run("uninstall", "--profile", str(profile))
                for f in (profile.parent / "profiles.ini", profile / "user.js"):
                    f.unlink(missing_ok=True)

    def test_an_empty_legacy_folder_does_not_hide_xdg_profiles(self):
        legacy = self.sandbox.home / ".mozilla" / "firefox"
        legacy.mkdir(parents=True)
        (legacy / "profiles.ini").write_text("[General]\nStartWithLastProfile=1\nVersion=2\n", encoding="utf-8")
        profile = self.place(".config/mozilla/firefox")
        r = self.install()
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertTrue(self.customized(profile))

    def test_xdg_config_home_is_respected(self):
        self.sandbox.env["XDG_CONFIG_HOME"] = str(self.sandbox.root / "xdg")
        profile = self.sandbox.root / "xdg" / "mozilla" / "firefox" / "p.default"
        profile.mkdir(parents=True)
        (profile.parent / "profiles.ini").write_text(
            PROFILES_INI.format(name="default-release", folder="p.default"), encoding="utf-8")
        r = self.install()
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertTrue(self.customized(profile))

    def test_with_a_default_in_each_place_the_one_used_last_is_the_default(self):
        legacy = self.place(".mozilla/firefox", folder="a.old")
        xdg = self.place(".config/mozilla/firefox", folder="b.new")
        for profile, when in ((legacy, 1_000_000_000), (xdg, 1_700_000_000)):
            (profile / "prefs.js").write_text("", encoding="utf-8")
            os.utime(profile / "prefs.js", (when, when))
        r = self.install()
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertTrue(self.customized(xdg))
        self.assertFalse(self.customized(legacy))

    def test_a_name_used_in_two_places_asks_for_the_path(self):
        legacy = self.place(".mozilla/firefox", folder="a.one")
        xdg = self.place(".config/mozilla/firefox", folder="b.two")
        r = self.install("--profile", "default-release")
        self.assertNotEqual(0, r.returncode)
        self.assertIn("several profiles are named 'default-release'", r.stderr)
        self.assertFalse(self.customized(legacy) or self.customized(xdg))
        r = self.install("--profile", str(xdg))
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertTrue(self.customized(xdg))


class ListingTests(PlacesCase):
    def test_with_profiles_in_several_places_the_list_shows_each_folder_and_firefox(self):
        deb = self.sandbox.root / "usr" / "lib" / "firefox"  # never the real one
        self.place(".mozilla/firefox", name="deb", folder="a.deb", platform_dir=str(deb))
        self.place(".config/mozilla/firefox", name="tarball", folder="b.tarball",
                   platform_dir=str(self.sandbox.root / "opt" / "firefox"))
        self.place("snap/firefox/common/.mozilla/firefox", name="snap", folder="c.snap",
                   platform_dir="/snap/firefox/7000/usr/lib/firefox")
        self.place(".var/app/org.mozilla.firefox/.mozilla/firefox", name="flatpak", folder="d.flatpak",
                   platform_dir="/app/lib/firefox")
        self.place(".var/app/org.mozilla.firefox/config/mozilla/firefox", name="new", folder="e.new")
        r = self.install("--interactive", stdin="\n")
        self.assertEqual(0, r.returncode, r.stderr)
        rows = {line.split()[1]: line for line in r.stdout.splitlines()
                if line.lstrip()[:1].isdigit() and line.split()[1] != "default"}
        expected = {"deb": ("~/.mozilla/firefox/a.deb", "deb"),
                    "tarball": ("~/.config/mozilla/firefox/b.tarball", "tarball"),
                    "snap": ("~/snap/firefox/common/.mozilla/firefox/c.snap", "snap"),
                    "flatpak": ("~/.var/app/org.mozilla.firefox/.mozilla/firefox/d.flatpak", "flatpak"),
                    "new": ("~/.var/app/org.mozilla.firefox/config/mozilla/firefox/e.new", "never started")}
        self.assertEqual(set(expected), set(rows), r.stdout)
        for name, (folder, firefox) in expected.items():
            with self.subTest(name=name):
                self.assertIn(f"  {folder}  ", rows[name])
                self.assertIn(f"  {firefox}  ", rows[name])

    def test_with_one_place_the_list_keeps_short_folder_names(self):
        self.place(".mozilla/firefox", folder="a.deb")
        r = self.install("--interactive", stdin="\n")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn("  a.deb  ", r.stdout)
        self.assertNotIn("~/.mozilla", r.stdout)


class PackagedFirefoxTests(PlacesCase):
    """Snap and flatpak get the profile features only: root features are skipped with a message."""

    def setUp(self):
        super().setUp()
        self.sandbox.write("feats/rooted/manifest.toml", ROOT_FEATURE)
        self.sandbox.write("feats/rooted/autoconfig.js", "// rooted\n")
        self.sandbox.write("feats/rooted/prefs.js", 'user_pref("rooted.pref", true);\n')
        # A deb Firefox the usual places find, and where the system flatpak keeps Firefox:
        # neither gets anything from a snap or flatpak profile.
        self.installs = [self.sandbox.root / "usr" / "lib" / "firefox",
                         self.sandbox.root / "var" / "lib" / "flatpak" / "app" / "org.mozilla.firefox"
                         / "current" / "active" / "files" / "lib" / "firefox"]
        for d in self.installs:
            d.mkdir(parents=True)
        self.sandbox.env["FIREFOX_CUSTOM_INSTALL_DIRS"] = os.pathsep.join(map(str, self.installs))

    def install_rooted(self):
        return self.install("--features-dir", str(self.sandbox.root / "feats"),
                            config='[features]\nrooted = true\n')

    def assert_profile_features_only(self, profile, r, kind):
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn('user_pref("rooted.pref", true);', (profile / "user.js").read_text(encoding="utf-8"))
        self.assertIn(f"{kind} Firefox", r.stderr)
        self.assertIn("root features", r.stderr)
        for d in self.installs:
            self.assertEqual([], [p for p in d.rglob("*") if p.is_file()])

    def test_a_flatpak_profile_installs_without_writing_to_the_flatpak(self):
        for folder, platform_dir in (("ran", "/app/lib/firefox"), ("never-ran", None)):
            with self.subTest(folder=folder):
                profile = self.place(".var/app/org.mozilla.firefox/.mozilla/firefox", folder=folder,
                                     platform_dir=platform_dir)
                self.assert_profile_features_only(profile, self.install_rooted(), "flatpak")
                (profile.parent / "profiles.ini").unlink()

    def test_a_snap_profile_never_started_gets_the_profile_features_only(self):
        profile = self.place("snap/firefox/common/.mozilla/firefox")
        self.assert_profile_features_only(profile, self.install_rooted(), "snap")
