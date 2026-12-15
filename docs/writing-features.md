# Writing features

A feature is a folder under `firefox_custom/features/` (or under `~/.config/firefox-custom/features/`,
or any folder listed in `feature_dirs` of your config). Adding the folder is all it
takes: the installer, the wizard and the catalogue (`python3 -m firefox_custom docs`)
all discover it with no other change. A feature with a script runs with full browser
privileges: see the [security note](configuration.md#security).

## Folder layout

```
firefox_custom/features/my-feature/
  manifest.toml     required
  prefs.js          optional: user_pref lines, written to user.js
  chrome.css        optional: CSS, written to userChrome.css
  autoconfig.js     optional: script for the root (autoconfig) layer (see Scripts below)
  keys.json         optional: custom shortcuts, merged into customKeys.json
  options/<option>/<choice>/<same files>   optional: per-choice payloads of an enum option
```

A feature with a `chrome.css` is "visual" and should get a Chrome / Firefox default /
Firefox customized screenshot trio; nothing checks it. Its catalogue page shows the shots that
exist, and no Screenshots section until one does.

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

- A string option may have a `pattern` (a regular expression the whole value must match) and a
  `pattern_hint` shown when it does not.
- Enum options select files: the installer also reads `options/width/large/prefs.js`
  (and `chrome.css`, `autoconfig.js`, `keys.json`) after the feature's own file.
- Number and string options are substituted by name: `{{delay}}` in `prefs.js` or
  `chrome.css` becomes the chosen value. String values must be a single line.
- Scripts (`autoconfig.js`) read option values from prefs instead, as described below;
  `{{delay}}` in a script is an invalid manifest.

## Scripts: feature switches and option prefs

Firefox reads one `mozilla.cfg` for all profiles, but features are chosen per profile. So
each script runs only in the profiles that enabled its feature: the installer puts every
script in `mozilla.cfg` inside a check of its **feature switch**, the pref
`firefox-custom.<id>.enabled` in the profile's `user.js`. A feature author writes nothing
for this. The switch is `true` where the feature is enabled, and an explicit `false` where
it was turned off or the config says `autoconfig = false` (Firefox keeps a line removed from
`user.js` in `prefs.js`, so leaving it out would not turn it off).

Each option value of an enabled feature with a script is the string pref
`firefox-custom.<id>.<option>`, for every option type. Prefs hold no fractions, so a number
comes as text; read it with `Number(...)`:

```js
const delay = Number(Services.prefs.getStringPref("firefox-custom.my-feature.delay"));
```

Prefs are readable when `mozilla.cfg` runs. Options are changed in the config, then `install`
and a restart of Firefox; not in `about:config`: `user.js` sets the value again at every start.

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
exactly when the preset turns it on.

## Documenting

Run `python3 -m firefox_custom docs` and commit `docs/features/`. Generate the
screenshots with `python3 tools/screenshots.py` (throwaway profiles in a virtual display), or add real images at `docs/screenshots/<id>/chrome.png`,
`firefox-default.png` and `firefox-customized.png`.
