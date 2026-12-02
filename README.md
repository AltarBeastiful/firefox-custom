# firefox-custom

Make Firefox feel like Chrome, so switching is painless.

firefox-custom applies a set of small, reversible tweaks (preferences, CSS, an
optional autoconfig script) to your Firefox profile: Chrome-like tabs, menus,
address bar, keyboard shortcuts and more. Every tweak is a self-contained
feature you can turn on or off.

## Quick start

With [uv](https://docs.astral.sh/uv/) (it fetches a suitable Python if you have none):

```sh
uvx firefox-custom install                   # interactive wizard
```

Or install it once with `uv tool install firefox-custom` or `pipx install firefox-custom`,
then run `firefox-custom install`. Without uv, Python 3.11 or newer is enough:
download a release (below) and run `python3 -m firefox_custom install` from the unpacked folder.

Or from a config file that starts from the Chrome-parity preset:

```toml
# config.toml
extends = "chrome-parity"

[features]
gamma22-colors = false
```

```sh
python3 -m firefox_custom install --config config.toml
python3 -m firefox_custom status
python3 -m firefox_custom uninstall          # removes everything installed
```

Add `--no-autoconfig` to stay on the profile layer (no root needed). Close
Firefox before installing.

**Root.** Only features marked `root = true` (the autoconfig layer) write into
Firefox's install directory, and only then is `sudo` used, and only when that
directory is not writable. Everything else lives in your profile and needs no
root. Snap Firefox does not support the autoconfig layer.

**Tested versions.** Each feature lists the Firefox versions it was verified on
in `tested_versions`: `"161"` or `"161.0"` (any 161.x) or an inclusive range of
major versions such as `"160-165"`. Installing on another version prints a
warning and still installs. If the version cannot be determined (no
`application.ini`), a note says so; pass `--firefox-version` to set it.

**Uninstall.** `uninstall` removes the managed blocks and restores files the
installer replaced or deleted from `firefox-custom-backups` (an empty `user.js`
comes back empty; a file you changed after installing is left as you changed
it). The shared autoconfig files and generated assets (such as the ICC profile)
belong to every profile, so uninstalling one profile keeps them while another
profile in `profiles.ini` still has features installed, and says so; the last
profile removes them (a foreign file the installer replaced there is restored).

## Download

The newest release is always at a fixed URL:

- <https://github.com/AltarBeastiful/firefox-custom/releases/latest/download/firefox-custom.tar.gz>
- <https://github.com/AltarBeastiful/firefox-custom/releases/latest/download/firefox-custom.zip>

Each release also carries the wheel and source distribution, and
`uvx --from <wheel URL> firefox-custom install` works before the PyPI upload.
Each push to `main` that passes the tests publishes a new release (see `.github/workflows/release.yml`).

## Documentation

- [Switching from Chrome](docs/switching-from-chrome.md): the guide for new Firefox users
- [Feature catalogue](docs/features/index.md): every feature, its options and tested versions
- [Writing features](docs/writing-features.md): the manifest format and folder layout

Regenerate the catalogue after adding or changing a feature:

```sh
python3 -m firefox_custom docs
```

## Tests

```sh
python3 -m unittest
```

## License

[MIT](LICENSE)
