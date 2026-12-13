# firefox-custom

Make Firefox feel like Chrome, so switching is painless.

Chrome-style tabs, context menus, address bar and shortcuts, applied to your
Firefox profile as small, reversible features you can turn on or off one by one.
No hand-editing of `userChrome.css` or `user.js`.

## Chrome parity

- **Tabs:** narrow tabs when the tab bar is crowded to avoid lateral scroll.
- **Ctrl+W twice** to close a pinned tab for easier removal.
- **Chrome context menus:** same order, sizes and shortcut hints, plus Translate Page.
- **Address bar behavior:** site favicon while you type, latest favicon always saved, history autofill, no trending searches.
- **Silent Alt key:** tapping Alt no longer steals focus to the menu bar.
- **Tab sound icon** like Chrome instead of a mute button, and no blocked-autoplay clutter.
- **Clean new tab:** no top sites, stories or widgets.
- **Pick up where you left off** and **install sites as apps**.
- **Chrome-like colors:** lighter dark shades on Linux/Wayland.

Every feature has a page with before and after screenshots in the
[feature catalogue](docs/features/index.md).

## Install

```sh
uvx firefox-custom install        # interactive wizard, nothing to install first
```

[uv](https://docs.astral.sh/uv/) fetches a suitable Python if you have none. Prefer a
permanent command? `uv tool install firefox-custom` or `pipx install firefox-custom`,
then run `firefox-custom install`. Without either, Python 3.11+ is enough: download
the [latest release](https://github.com/AltarBeastiful/firefox-custom/releases/latest)
and run `python3 -m firefox_custom install` from the unpacked folder.

Close Firefox first. The wizard asks for the profile, then lets you pick features and
options (such as pinned tab width), and saves your choices as that profile's config.

## Usage

```sh
firefox-custom install                # apply every configured profile's config, asking nothing
firefox-custom install --profile work # only that profile (the wizard if it has no config yet)
firefox-custom configure              # change a profile's choices with the wizard, then install
firefox-custom status                 # what is installed, and what is missing or out of date
firefox-custom uninstall              # removes everything and restores your files
```

Each profile has its own config, `profiles/<profile folder>.toml` in your config folder
(`~/.config/firefox-custom` on Linux, `~/Library/Application Support/firefox-custom` on
macOS, `%APPDATA%\firefox-custom` on Windows). A bare `install` applies them all, for
instance after an upgrade; edit one by hand, then run `install`. A config whose profile
folder is not in `profiles.ini` is skipped (pass `--profile <its path>`).

On Linux, profiles are looked for wherever Firefox keeps them: `~/.mozilla/firefox`,
`~/.config/mozilla/firefox` (Firefox 147+, or under `$XDG_CONFIG_HOME`), the snap's
`~/snap/firefox/common/.mozilla/firefox` and the flatpak's `~/.var/app/org.mozilla.firefox`.
The profile list says which Firefox each one last ran with; `--firefox-dir` looks in one
folder only.

A config lists only where the profile differs from its preset. `configure` starts from the
profile's config and keeps what it does not ask about (`[prefs]`, `feature_dirs`, `extends`,
advanced option values); it drops comments, and keeps the previous file as `.bak`. When an
upgrade adds a feature to the preset, `install` turns it on and names it first, marking those
that need root. One that conflicts with a feature your config turns on is left off, with a note.

You can also write a config yourself, starting from the Chrome-parity preset:

```toml
# my.toml
extends = "chrome-parity"

[features]
gamma22-colors = false

[options.pinned-tab-width]
width = "larger"        # default | large | larger (Chrome-like)
```

```sh
firefox-custom install --config my.toml --all-profiles
```

`--config` applies the file to the profiles named by `--profile` or `--all-profiles` (else to
the one its `profile = "..."` key names, else the one you choose from a list, or the
default one when not run from a terminal) and saves a copy as each one's
config, with relative `feature_dirs` made absolute. Every key, your own presets and how to
change options are in [Configuration](docs/configuration.md).

Useful flags: `--profile <name|path>`, `--all-profiles`, `--no-autoconfig`.
Re-running the same config changes nothing, and no profile is ever created.

**Something does not work?** Run `firefox-custom status` first. It compares what was
installed with the files on disk: a `mozilla.cfg` removed by a Firefox update, scripts
that never reached it, a script from another version, a managed block edited by hand. It
says which root features are running and what to run about each problem, most often
`firefox-custom install`. After a Firefox update, how to back out, and which Firefox
packagings get what: [Troubleshooting](docs/configuration.md#troubleshooting).

## Where it's installed

- **Your profile only, by default.** Preferences go in a marked block of `user.js`
  (your own prefs are never edited), styles in `userChrome.css`, shortcuts in
  `customKeys.json`. Every changed file is backed up first. What was installed, and how
  to undo it, is kept in the profile's `firefox-custom.json`.
- **Root, only when you allow it.** Features marked `root = true` add an autoconfig
  script to Firefox's install folder; `sudo` is used for that step alone, and only if the
  folder is not writable. Do not run firefox-custom itself with `sudo`: it refuses.
  If that step fails, the profile part stays installed and re-running `install`
  finishes the job. On Windows, run from an administrator terminal. Pass
  `--no-autoconfig` to skip it. Root features run with full browser privileges: see the
  [security note](docs/configuration.md#security). **Snap and flatpak Firefox get the profile features
  only**: root features are skipped, with a message. The Firefox install is the one the
  profile last ran with; `--install-dir` overrides it.
- **Uninstall** restores replaced files exactly and takes the prefs it set out of
  `prefs.js` (with Firefox closed).
- **Shared files.** One `mozilla.cfg` serves every profile of a Firefox install: an
  install adds or replaces its own features' scripts and keeps the others. It and its
  loader are removed when the last customized profile in your `profiles.ini` is
  uninstalled; the generated color profile once no profile there wants it. Two limits: a profile
  installed by path outside `profiles.ini` is not counted, and another OS user of the
  same Firefox must run `install` again after that last uninstall.
- **Coming from 0.3.0?** Remove it first with
  `uvx firefox-custom@0.3.0 uninstall --all-profiles`; this version refuses to work over it.
- **Firefox versions.** Each feature lists the versions it was tested on
  (`"161"`, `"161.0"` or a range like `"160-165"`). Other versions get a warning, and
  the install goes ahead.

## Documentation

- [Switching from Chrome](docs/switching-from-chrome.md): shortcuts, imports, extensions
- [Feature catalogue](docs/features/index.md): every feature, its options and tested versions
- [Configuration](docs/configuration.md): config keys, presets, troubleshooting, security
- [Writing features](docs/writing-features.md): the manifest format, for your own or contributed features

## Development

```sh
python3 -m unittest                   # tests drive the CLI against a sandbox profile
python3 -m firefox_custom docs        # regenerate the feature catalogue
```

On Linux, `tests/test_smoke.py` also runs every shipped script in a headless copy of the local
Firefox (`/usr/lib/firefox`, `/opt/firefox`..., or `FIREFOX_INSTALL_DIR`); it is skipped without one.
A snap or flatpak Firefox cannot be copied and does not count.

Every push to `main` that passes the tests publishes a GitHub release
(`.github/workflows/release.yml`). PyPI uploads are started by hand.

## License

[MIT](LICENSE)
