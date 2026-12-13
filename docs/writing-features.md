# Writing features

A feature is a folder under `firefox_custom/features/` (or under `~/.config/firefox-custom/features/`,
or any folder listed in `feature_dirs` of your config). Adding the folder is all it
takes: the installer, the wizard and the catalogue (`python3 -m firefox_custom docs`)
all discover it with no other change.

## Folder layout

```
firefox_custom/features/my-feature/
  manifest.toml     required
  prefs.js          optional: user_pref lines, written to user.js
  chrome.css        optional: CSS, written to userChrome.css
  autoconfig.js     optional: script for the root (autoconfig) layer
  keys.json         optional: custom shortcuts, merged into customKeys.json
  options/<option>/<choice>/<same files>   optional: per-choice payloads of an enum option
```

A feature with a `chrome.css` is "visual": its catalogue page requires a Chrome /
Firefox default / Firefox customized screenshot trio. Pref-only features may skip them.

## manifest.toml

```toml
id = "my-feature"              # must equal the folder name
title = "Short title"
description = "One sentence on what changes, as seen by the user."
category = "tabs"              # tabs, menus, address bar, toolbar, colors, keyboard, new tab, privacy, startup
platforms = ["linux", "windows", "macos"]
root = false                   # true exactly when the feature has an autoconfig.js
tested_versions = ["161.0"]    # Firefox versions it was verified on; others get a warning
                                # entries: "161" or "161.0" (any 161.x), or "160-165" (inclusive majors)
requires = []                  # ids of features that must also be on
conflicts = []                 # ids of features that cannot be on together
layout = "azerty"              # optional: keyboard-layout-specific feature (only azerty today)
assets = ["srgb-gamma22-firefox.icc"]   # optional: generated files the feature needs
```

All fields up to `conflicts` are required. An invalid manifest stops the command with
a message naming the feature and the field.

`root` is `true` exactly when the feature has an `autoconfig.js`, either its own or under
`options/<option>/<choice>/`. A script with `root = false`, or `root = true` without one,
is an invalid manifest.

## Options

Declare options as tables under `[options]`. Each has a `type` (`enum`, `number` or
`string`) and a `description`, shown by the wizard and the catalogue. An enum also lists its
`choices`; a number has a `min` and a `max` (both allowed). An option with `advanced = true` is
not asked by the wizard; a config can still set it.

```toml
[options.width]
type = "enum"
description = "Width of pinned tabs."
choices = ["default", "large", "larger"]

[options.delay]
type = "number"
description = "Seconds before the toast closes."
min = 1
max = 10
advanced = true
```

Manifests give no default values: presets do. Users set values in their config
(`[options.my-feature]` then `width = "large"`) or in a preset it extends, and `install` stops,
naming the option, when an enabled feature has a value set in neither.

- Enum options select files: the installer also reads `options/width/large/prefs.js`
  (and `chrome.css`, `autoconfig.js`, `keys.json`) after the feature's own file.
- Number and string options are substituted by name: `{{delay}}` in a payload file
  becomes the chosen value. String values must be a single line.

## Assets

Some files cannot be shipped, so they are generated at install time into the user data
directory (the ICC color profile today). List the asset names in `assets` and refer to
the generated file's path with `{{asset:name}}` in a payload file:

```js
user_pref("gfx.color_management.display_profile", "{{asset:srgb-gamma22-firefox.icc}}");
```

The path is escaped for the file type and differs per user. Assets a feature no longer
needs are removed on the next install or on uninstall.

## Presets

A preset in `firefox_custom/presets/` lists features and option values under `[features]` and
`[options.<id>]`; configs pick one with `extends = "name"`. To add a feature to
the Chrome-parity set, add `my-feature = true` to `firefox_custom/presets/chrome-parity.toml`,
with a value for each of its options under `[options.my-feature]`. A feature is on by default
exactly when the preset lists it.

## Documenting

Run `python3 -m firefox_custom docs` and commit `docs/features/`. Generate the
screenshots with `python3 tools/screenshots.py` (throwaway profiles in a virtual display), or add real images at `docs/screenshots/<id>/chrome.png`,
`firefox-default.png` and `firefox-customized.png`.
