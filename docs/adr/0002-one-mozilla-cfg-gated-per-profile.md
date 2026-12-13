---
status: accepted
---

# One mozilla.cfg per Firefox install, gated per profile

Firefox reads one `mozilla.cfg` for all profiles, but features are chosen per profile. The file holds every script that any profile of that install wants, built from the profiles' records, and each script runs only where a pref in the profile's `user.js` turns it on; scripts read their option values from prefs too. Reading such a pref from `mozilla.cfg` was checked on Firefox 162.

## Considered Options

- Writing the file from the config being installed (what v0.3.0 does): installing one profile removes another's features.
- Writing the union of all profiles' scripts without gating: a feature enabled for one profile runs in all of them.
