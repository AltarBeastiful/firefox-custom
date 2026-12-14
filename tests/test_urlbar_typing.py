"""Typing in the address bar of a headless copy of the local Firefox, with learned-top-result on.

A probe feature seeds the history, types one character at a time and reports what the field holds.
Skipped without a local Firefox, as the smoke tests.
"""
import json
import unittest

from tests.test_smoke import FIREFOX, TEST_PREFS, FirefoxCopyCase

PROBE_MANIFEST = """id = "typing-probe"
title = "Typing probe"
description = "Types in the address bar and reports the field."
category = "address bar"
platforms = ["linux"]
root = true
tested_versions = []
requires = []
conflicts = []
"""

PROBE = """{
  const typeInUrlbar = async win => {
    const { PlacesUtils } = ChromeUtils.importESModule("resource://gre/modules/PlacesUtils.sys.mjs");
    const sleep = ms => new Promise(done => win.setTimeout(done, ms));
    // Two habits: twelve visits on twelve different days.
    const visits = Array.from({ length: 12 }, (_, day) =>
      ({ date: new Date(Date.now() - day * 86400000), transition: PlacesUtils.history.TRANSITIONS.TYPED }));
    await PlacesUtils.history.insertMany([
      { url: "https://musescore.com/", title: "Sheet music", visits },
      { url: "https://calendar.google.com/", title: "Google Calendar", visits },
    ]);
    // Real key events, so that the address bar sees what a keyboard would send.
    const keyboard = Cc["@mozilla.org/text-input-processor;1"].createInstance(Ci.nsITextInputProcessor);
    keyboard.beginInputTransactionForTests(win);
    const urlbar = win.gURLBar;
    const field = urlbar.inputField;
    for (const text of TEXTS) {
      urlbar.blur();
      urlbar.value = "";
      urlbar.focus();
      const states = [];
      // Every time the blue hint is hidden or rewritten while typing.
      const hint = win.document.getElementById("firefox-custom-address-hint");
      const hints = [];
      const watch = new win.MutationObserver(() =>
        hints.push(hint.style.display == "none" ? null : hint.textContent));
      watch.observe(hint, { attributes: true, childList: true });
      for (const key of text) {
        const event = new win.KeyboardEvent("", { key });
        keyboard.keydown(event);
        keyboard.keyup(event);
        await sleep(100);
        await urlbar.lastQueryContextPromise;
        await sleep(200);
        const shown = hint.style.display == "none" ? null : hint.textContent;
        states.push([field.value, field.value.slice(0, field.selectionStart), shown, hints.splice(0)]);
      }
      watch.disconnect();
      smoke.ran.push(states);
    }
  };
  const start = win => {
    Services.obs.removeObserver(start, "browser-delayed-startup-finished");
    smoke.pending.push(new Promise(done => win.setTimeout(done, 500))
      .then(() => typeInUrlbar(win)).catch(Components.utils.reportError));
  };
  Services.obs.addObserver(start, "browser-delayed-startup-finished");
}
"""


@unittest.skipUnless(FIREFOX, "no local Firefox install to copy")
class UrlbarTypingTests(FirefoxCopyCase):
    def type(self, *texts: str) -> list:
        """For each text, the (field, typed part) after each of its keys."""
        box = self.sandbox
        # The terms of use dialog of a new profile would hold the focus.
        box.write("profile/user.js", TEST_PREFS + 'user_pref("termsofuse.bypassNotification", true);\n')
        box.write("mine/typing-probe/manifest.toml", PROBE_MANIFEST)
        box.write("mine/typing-probe/autoconfig.js", PROBE.replace("TEXTS", json.dumps(texts)))
        self.install_into_copy(f'extends = "chrome-parity"\nfeature_dirs = ["{box.root / "mine"}"]\n'
                               '[features]\ntyping-probe = true\n')
        errors, states = self.run_firefox_report()
        self.assertEqual([], errors)
        self.assertEqual(len(texts), len(states), "the probe did not finish typing")
        return states

    def test_space_can_be_typed_while_a_completion_shows(self):
        domain, title = self.type("mus ", "google c")
        # A domain is being completed: the space is typed and ends the completion.
        self.assertEqual(["musescore.com/", "mus"], domain[2][:2])
        self.assertEqual(["mus ", "mus "], domain[3][:2])
        # A title that goes on after the space keeps completing.
        self.assertEqual("google ", title[6][1])
        self.assertEqual("google C", title[7][1].replace("google c", "google C"))

    def test_address_hint_stays_put_while_the_suggestion_does(self):
        title, = self.type("google cal")
        hint = " - calendar.google.com/"
        first = next(i for i, state in enumerate(title) if state[2] == hint)
        self.assertLess(first, len(title) - 3, "the hint came too late to test anything")
        for _, typed, shown, changes in title[first + 1:]:
            self.assertEqual(hint, shown, typed)
            self.assertNotIn(None, changes, f"the hint flashed at {typed!r}")


if __name__ == "__main__":
    unittest.main()
