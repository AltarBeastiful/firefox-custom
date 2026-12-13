---
status: accepted
---

# One mozilla.cfg per Firefox install, gated per profile

Firefox reads one `mozilla.cfg` for all profiles, but features are chosen per profile. The file keeps the scripts already in it: an install adds or replaces only its own features' scripts, keyed by feature id, and the file is removed with the last customized profile of the OS user. Each script runs only where its feature switch (`firefox-custom.<feature>.enabled`, in the profile's `user.js`) is true; scripts read their option values from prefs too. Reading such a pref when `mozilla.cfg` loads was checked on Firefox 162.

A switched-off feature gets an explicit `false`, and uninstall removes our pref names from `prefs.js`: Firefox copies `user.js` values into `prefs.js`, so a line removed from `user.js` keeps its last value (checked on Firefox 162). For the same reason options are changed in the config, not in `about:config`: `user.js` overrides that at every start.

## Considered Options

- Writing the file from the config being installed (what v0.3.0 does): installing one profile removes another's features.
- Writing the union of all profiles' scripts without gating: a feature enabled for one profile runs in all of them.
- Rebuilding the file from every profile's record, through a registry of profiles: one OS user cannot see another's records, so an install by one would remove the other's scripts; and the registry and script copies are more than gating needs, since a script switched off is harmless.
