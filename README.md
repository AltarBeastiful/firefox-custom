# firefox-custom

Make Firefox feel like Chrome, so switching is painless.

firefox-custom applies a set of small, reversible tweaks (preferences, CSS, an
optional autoconfig script) to your Firefox profile: Chrome-like tabs, menus,
address bar, keyboard shortcuts and more. Every tweak is a self-contained
feature you can turn on or off.

## Quick start

Requires Python 3.11 or newer and nothing else.

```sh
git clone <repository-url> firefox-custom
cd firefox-custom
python3 -m firefox_custom install            # interactive wizard
```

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
