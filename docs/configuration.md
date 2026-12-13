# Configuration, troubleshooting and security

## Where configs live

Each profile has its own config, `profiles/<profile folder name>.toml` in the firefox-custom
config folder:

| System  | Config folder                                                  |
|---------|----------------------------------------------------------------|
| Linux   | `~/.config/firefox-custom` (or `$XDG_CONFIG_HOME/firefox-custom`) |
| macOS   | `~/Library/Application Support/firefox-custom`                 |
| Windows | `%APPDATA%\firefox-custom`                                     |

`FIREFOX_CUSTOM_CONFIG_DIR` replaces that folder. Next to `profiles/`, two optional folders
hold your own work: `presets/` and `features/`.

The configured profiles are exactly the files in `profiles/`. The file is named after the
profile's folder (`abcd1234.default-release.toml`), not its display name. A config whose
folder is not in a `profiles.ini` is skipped by a bare `install`, with a note; pass
`--profile <its path>` to install it.

The config is what you want; the profile's record (`firefox-custom.json` in the profile) is
what was installed. `status` shows the record; `install` makes the profile match the config.

## Config keys

```toml
extends = "chrome-parity"          # the preset to start from

autoconfig = false                 # profile features only: no root features in this profile

feature_dirs = ["~/firefox-features", "more-features"]

[features]
gamma22-colors = false             # off, although the preset turns it on
azerty-tab-shortcuts = true        # on, although the preset does not list it

[options.pinned-tab-width]
width = "large"

[prefs]
"browser.tabs.closeWindowWithLastTab" = false
"browser.startup.homepage" = "https://example.org"
```

A config written by the wizard or `configure` lists only where the profile differs from its
preset; you can write a full one by hand too.

**`extends`**: the name of a preset. Its features and option values come first, and the
config's own `[features]` and `[options]` go on top. The shipped preset is `chrome-parity`.
Without `extends`, the config starts from nothing: only the features it turns on are
installed, and each of their options must be set. When a newer firefox-custom adds a feature
to the preset, the next `install` turns it on and names it first.

**`[features]`**: `<feature id> = true` or `false`. The ids and what each does are in the
[feature catalogue](features/index.md). An unknown id turned on stops `install`, naming it.

**`[options.<feature id>]`**: `<option> = value`, one table per feature. Each option has a
type, a range or list of choices, and a description in the catalogue. A value of the wrong
type or out of range stops `install`, naming the option. Options marked advanced are not
asked by the wizard; set them here. Options of a feature that is off are ignored.

**`[prefs]`**: any Firefox pref, as a string, an integer or `true`/`false`. They are written
to the managed block of the profile's `user.js`, after the features' prefs, so they win over
a feature that sets the same pref. Quote the names: in TOML, a bare `browser.tabs.x = 1`
makes nested tables, which `install` refuses.

**`autoconfig`**: `false` keeps root features out of this profile: their scripts are not
added to `mozilla.cfg`, and their feature switches (the `firefox-custom.<id>.enabled` prefs
in `user.js`) are written as `false`, so a script another profile put there does not run here. `--no-autoconfig` does the same for
one run. Default: `true`.

**`feature_dirs`**: folders of your own features, each holding one folder per feature (see
[Writing features](writing-features.md)). A relative path is taken from the config file's
folder; `~` is expanded. Features are looked for in these folders first, then in
`features/` of the config folder, then among the shipped ones: a folder named like a shipped
feature replaces it. Read the [security note](#security) before adding one.

**`profile`**: only in a file given with `--config`: which profile to apply it to, by name or
folder path, when neither `--profile` nor `--all-profiles` is passed (those win, with a
note). The copy saved as each profile's config has no `profile` key; in a saved config it is
ignored, with a note.

`configure` keeps `extends`, `[prefs]`, `feature_dirs` and option values it does not ask
about; it drops comments and keeps the previous file as `<name>.toml.bak`.

## Your own presets

A preset is a file `presets/<name>.toml` in the config folder, with `[features]` and
`[options.<id>]` tables like a config, and its own `extends` if it builds on another preset.
`extends = "<name>"` in a config looks for your presets first, then the shipped ones, so a
`presets/chrome-parity.toml` of yours replaces the shipped one. `[prefs]`, `autoconfig` and
`feature_dirs` are read from the config only, never from a preset.

```toml
# ~/.config/firefox-custom/presets/work.toml
extends = "chrome-parity"

[features]
restore-session = false
```

## Changing options

Change an option in the profile's config (by hand or with `configure`), then run `install`
and restart Firefox. Do not change firefox-custom's prefs in `about:config`: they live in
`user.js`, which Firefox reads again at every start, so the change is undone at the next
start. The same holds for the prefs under `[prefs]`.

## Troubleshooting

**Start with `firefox-custom status`.** For each profile it lists the installed features and
their options, says which root features are running, where the autoconfig is installed, and
each problem found on disk with what to run about it: a `mozilla.cfg` that was removed, a
script that never reached it or comes from another version, a managed block edited by hand,
a feature this version no longer has.

**After a Firefox update.** A package update (deb, rpm) or a tarball's self-update can
replace Firefox's install folder and remove `mozilla.cfg` and its loader: profile features
keep working, root features stop. Run `firefox-custom install` again. A new Firefox version
also brings warnings about features not tested on it; the install goes ahead.

**Backing out.**

- One feature: set it to `false` under `[features]` and run `install`. Its styles and
  shortcuts leave and its script is switched off for this profile, but Firefox keeps the prefs it set in `prefs.js`; to get Firefox's own
  values back, run `uninstall` then `install` with Firefox closed.
- All root features of a profile: `autoconfig = false` in its config, then `install`.
- The last change to a config (by `configure`, the wizard or `install --config`): rename
  `<name>.toml.bak` back to `<name>.toml`, then `install`. Only one earlier version is kept.
- Everything: `firefox-custom uninstall` (with `--profile` or `--all-profiles`) restores the
  replaced files and takes the prefs it set out of `prefs.js`. Run it with Firefox closed;
  otherwise it says to run it again for `prefs.js`. The configs stay; delete `profiles/` to
  forget them, or run `install` to put everything back.

**Supported Firefox packagings.**

| Firefox                                      | Profile features | Root features |
|----------------------------------------------|------------------|---------------|
| deb (`/usr/lib/firefox`, `firefox-esr`)      | yes              | yes           |
| tarball (`/opt/firefox`, or `--install-dir`) | yes              | yes           |
| rpm (`/usr/lib64/firefox`)                   | yes              | untested      |
| snap                                         | yes              | no            |
| flatpak                                      | yes              | no            |
| macOS (`/Applications/Firefox.app`)          | untested         | untested      |
| Windows (`Program Files\Mozilla Firefox`)    | untested         | untested      |

"Untested" means firefox-custom installs the features there, but nobody has tried them yet.

Snap and flatpak Firefox cannot load a `mozilla.cfg`: root features are skipped there, with a
message. On Ubuntu, the `firefox` deb package installs the snap. The Firefox install used is
the one the profile last ran with (from its `compatibility.ini`); `--install-dir` overrides
it. The profile list says which Firefox each profile ran with, and "never started" for one
that never did.

**Shared files.** `mozilla.cfg` and its loader serve every profile of a Firefox install, for
every OS user; they are removed with the last customized profile found in your
`profiles.ini` files. The generated color profile serves every profile of one OS user, and is
removed once no profile there wants it. Two limits:

- A profile installed by path, outside every `profiles.ini`, is not counted: uninstalling
  the last listed profile removes `mozilla.cfg`, and the root features of that profile stop.
  Run `install --profile <its path>` again.
- Another OS user's profiles are not seen. After you uninstall your last profile, they lose
  `mozilla.cfg` too, and must run `install` again.

## Security

Root features run with Firefox's full privileges, not as web content. The loader
firefox-custom puts in the Firefox install folder sets `general.config.sandbox_enabled` to
`false`, which turns the autoconfig sandbox off: every script in `mozilla.cfg` can read and
write your files, start programs and reach the network, as you, in every profile of that
Firefox where its feature switch is on. The shipped scripts are short and in this repository
(`firefox_custom/features/*/autoconfig.js`); read them if you want to know what runs.

A config with `feature_dirs`, and the `features/` folder of the config folder, can add such
scripts, and can replace a shipped feature by giving a folder its name. So:

- Only list folders you trust, and that only you can write to.
- Read a config from someone else before passing it to `--config`, especially its
  `feature_dirs`.
- The wizard marks the features that need root, and so does `install` when a preset upgrade
  turns one on; `status` lists the root features running in a profile.
- `autoconfig = false` in a config, or `--no-autoconfig`, keeps every script out of that
  profile.

Writing to the Firefox install folder may need `sudo`; firefox-custom uses it for that step
alone and refuses to run as root.
