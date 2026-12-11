"""The matching algorithm of learned-top-result, run on tests/matching/cases.json with node.

The algorithm is the pure function chooseCompletion in the feature's autoconfig.js (between the
<matcher> markers); the cases say which page the typed text must complete to, or that nothing may
complete, for the situations that matter: text typed before for a longer text ("mu" for "music"),
ambiguity, one-off pages, habits, stale pages, several pages of one site...
"""
import json
import re
import shutil
import subprocess
import unittest

from tests.harness import ROOT

FEATURE = ROOT / "firefox_custom" / "features" / "learned-top-result"
CASES = json.loads((ROOT / "tests" / "matching" / "cases.json").read_text(encoding="utf-8"))

DRIVER = """
const fs = require("fs");
const source = fs.readFileSync(process.argv[1], "utf8");
const block = source.match(/\\/\\/ <matcher>([\\s\\S]*?)\\/\\/ <\\/matcher>/)[1];
const chooseCompletion = new Function(block + "; return chooseCompletion;")();
const { cfg, pages, cases } = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const out = cases.map(c => {
  const cands = c.use.map(u => Array.isArray(u) ? { ...pages[u[0]], ...u[1] } : { ...pages[u] });
  const got = chooseCompletion(c.typed, cands, cfg);
  return got && { url: got.url, reason: got.reason, text: got.text };
});
process.stdout.write(JSON.stringify(out));
"""


class MatchingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node not available")
        run = subprocess.run(
            [node, "-e", DRIVER, str(FEATURE / "autoconfig.js"), str(ROOT / "tests" / "matching" / "cases.json")],
            capture_output=True, text=True)
        if run.returncode:
            raise AssertionError(run.stderr)
        cls.got = json.loads(run.stdout)

    def test_every_case(self):
        failures = []
        for case, got in zip(CASES["cases"], self.got):
            if got != case["expect"]:
                failures.append(f"{case['name']}\n    expected {case['expect']}\n    got      {got}")
        self.assertEqual([], failures, "\n" + "\n".join(failures))

    def test_cases_cover_the_situations_that_matter(self):
        names = " ".join(c["name"] for c in CASES["cases"])
        for needle in ("musescore", "ambiguous", "habit", "ignored", "one site", "exact", "typed before"):
            self.assertIn(needle, names)

    def test_defaults_of_the_feature_are_the_ones_tested(self):
        manifest = (FEATURE / "manifest.toml").read_text(encoding="utf-8")
        options = dict(re.findall(r'\[options\.(\w+)\]\ntype = "number"\ndefault = ([\d.]+)', manifest))
        cfg = CASES["cfg"]
        for option, key in (("threshold", "threshold"), ("min_chars", "minChars"), ("min_visits", "minVisits"),
                            ("min_days", "minDays"), ("prefix_picks", "prefixPicks"), ("ratio", "ratio")):
            self.assertEqual(float(options[option]), float(cfg[key]), option)

    def test_the_matcher_is_pure(self):
        source = (FEATURE / "autoconfig.js").read_text(encoding="utf-8")
        block = re.search(r"// <matcher>(.*?)// </matcher>", source, re.S).group(1)
        for forbidden in ("Services", "PlacesUtils", "ChromeUtils", "Date.now", "{{"):
            self.assertNotIn(forbidden, block)


if __name__ == "__main__":
    unittest.main()
