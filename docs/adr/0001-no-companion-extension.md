---
status: accepted
---

# No companion extension; features use profile files and autoconfig

We refused moving features into a companion WebExtension (2026-12-13). As far as we know, an ordinary extension cannot restyle the address bar or set arbitrary `about:config` prefs, and the privileged experiment APIs that could are not signed by addons.mozilla.org. Features therefore stay as profile files (`user.js`, `userChrome.css`, `customKeys.json`) and autoconfig scripts, accepting that root features need elevated rights, depend on Firefox internals and do not work on snap.

Revisit if Firefox opens these capabilities to extensions signed for release builds.
