# firefox-custom

Makes Firefox behave like Chrome by installing small, reversible features into a person's Firefox.

## Language

**Feature**:
One customization that can be turned on or off on its own.
_Avoid_: tweak, plugin, module

**Root feature**:
A feature that needs a script next to Firefox's program files, and so may need elevated rights.
_Avoid_: autoconfig feature

**Preset**:
A named, shipped set of features and option values that a config starts from.

**Config**:
A person's choices: which features, with which option values, for which profile.
_Avoid_: settings, preferences

**Profile**:
A Firefox user profile. Features are installed per profile.

**Firefox install**:
One Firefox program on the machine, used by any number of profiles.
_Avoid_: installation

**Record**:
What was installed into one profile and how to undo it.
_Avoid_: state, journal

**Shared files**:
Files that several profiles depend on at once, such as the root features' scripts and the generated color profile.
