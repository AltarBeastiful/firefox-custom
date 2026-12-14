# How learned-top-result chooses

The address bar completes the page the typed text most plausibly stands for. The decision is a pure
function, `chooseCompletion` in `firefox_custom/features/learned-top-result/autoconfig.js` (between
the `<matcher>` markers). It receives the typed text and the candidate pages with what history says
of them, and returns a page or nothing. Nothing means Firefox's own autofill decides, as before.

Evidence is counted in "uses": a pick (`moz_inputhistory.use_count`, which Firefox decays) is one use,
a habit is one use per 4 days of visits (at most 30 days).

1. A page you picked for exactly the typed text at least `threshold` (2) times wins, unless another
   site was picked about as much (within 1.5x) for it.
2. Otherwise a site is eligible when picks for the typed text, or for a longer text it is the start of
   ("mu" for "music"), add up to `prefix_picks` (3) from 2 characters, or when it is a habit (at least
   `min_visits` visits over `min_days` days) whose title or home page host starts with the text, from
   `min_chars` characters. The eligible site with the most uses wins if it has `ratio` (2) times the
   uses of every other site, eligible or not.
3. Sites not visited for a year are ignored. Pages of one site never compete, and the page picked most
   for the text stands for the site. A shorter learned text is no evidence for a longer typed one
   ("a" learned, "ab" typed), nor is one pick.
4. What follows the typed text inline: the address when the host starts with the text (the host alone
   if the address is over 60 characters), so typing on does not change it; else the title when it starts
   with it and is at most 60 characters, else the most used learned text that starts with it, else
   nothing. When the completion does not show the domain, it is written after the field text.

Picking the completed page records the typed text for it, so "mus" completed and picked three times
makes "mu" complete too.

## The cases

`tests/matching/cases.json` lists the scenarios (reusable `pages`, then `cases` with the expected
answer) and `tests/test_matching.py` runs them with node. When a completion is wrong or missing, add
the case first (copy the pages' real numbers: visits, distinct days, picks), see it fail, then change
the rule.
