# firefox-custom

Makes Firefox behave like Chrome by installing small, reversible features into a person's Firefox.

## Language

**Feature**:
One customization that can be turned on or off on its own.
_Avoid_: tweak, plugin, module

**Root feature**:
A feature that needs a script next to Firefox's program files, and so may need elevated rights.
_Avoid_: autoconfig feature

**Profile feature**:
A feature written wholly into the profile, so it runs with any Firefox install. Snap and flatpak Firefox get these only.

**Preset**:
A named, shipped set of features and option values that a config starts from.

**Config**:
A person's choices for a profile: which features, with which option values.
_Avoid_: settings, preferences

**Profile**:
A Firefox user profile. Features are installed per profile.

**Firefox install**:
One Firefox program on the machine, used by any number of profiles.
_Avoid_: installation

**Record**:
What was installed into one profile and how to undo it.
_Avoid_: state, journal

**Feature switch**:
The pref in a profile's `user.js` (`firefox-custom.<feature>.enabled`) that lets a root feature's script run in that profile.
_Avoid_: gate, flag

**Shared files**:
Files several profiles depend on at once: `mozilla.cfg` and its loader (per Firefox install, across all OS users) and the generated color profile (per OS user).

**Managed block**:
The marked part of a profile's `user.js` or `userChrome.css` that firefox-custom writes; the rest of the file is the person's own.
