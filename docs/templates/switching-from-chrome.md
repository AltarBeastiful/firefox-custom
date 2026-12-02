# Switching from Chrome to Firefox

This guide is for people leaving Chrome. It covers where your shortcuts, data and
settings went, and which extensions replace the ones you used. Install the
customizations with `python3 -m firefox_custom install` to make Firefox look and
behave closer to Chrome; see the [feature catalogue](features/index.md) for what each
feature changes.

Visual feature pages carry a Chrome / Firefox default / Firefox customized screenshot
trio. The slots are placeholders for now and are filled in a later pass.

## Shortcut parity

Most shortcuts are identical. On macOS use Cmd instead of Ctrl.

| Action | Chrome | Firefox |
| --- | --- | --- |
| New tab | Ctrl+T | Ctrl+T |
| New window | Ctrl+N | Ctrl+N |
| New private window | Ctrl+Shift+N | Ctrl+Shift+P |
| Reopen closed tab | Ctrl+Shift+T | Ctrl+Shift+T |
| Close tab | Ctrl+W | Ctrl+W |
| Next / previous tab | Ctrl+Tab / Ctrl+Shift+Tab | Ctrl+Tab / Ctrl+Shift+Tab |
| Go to tab 1 to 8, last tab | Ctrl+1 to Ctrl+8, Ctrl+9 | Ctrl+1 to Ctrl+9 on Windows and macOS; Alt+1 to Alt+9 on Linux |
| Focus the address bar | Ctrl+L or F6 | Ctrl+L or F6 |
| Search from the address bar | Ctrl+K | Ctrl+K |
| Find in page | Ctrl+F | Ctrl+F |
| Bookmark this page | Ctrl+D | Ctrl+D |
| Bookmark manager | Ctrl+Shift+O | Ctrl+Shift+O (Library) |
| History | Ctrl+H | Ctrl+H (sidebar), Ctrl+Shift+H (Library) |
| Downloads | Ctrl+J | Ctrl+J (Ctrl+Shift+Y opens the Library) |
| Developer tools | F12 or Ctrl+Shift+I | F12 or Ctrl+Shift+I |
| Reload, hard reload | Ctrl+R, Ctrl+Shift+R | Ctrl+R, Ctrl+Shift+R |
| Clear browsing data | Ctrl+Shift+Delete | Ctrl+Shift+Delete |
| Task manager | Shift+Esc | Shift+Esc (about:processes) |
| Toggle bookmarks bar | Ctrl+Shift+B | Ctrl+Shift+B |

The AZERTY tab shortcuts feature makes Ctrl+1 to Ctrl+9 switch tabs without Shift, as in
Chrome, on AZERTY keyboards. See [its page](features/azerty-tab-shortcuts.md).

## Import your bookmarks

1. In Firefox press Ctrl+Shift+O to open the Library.
2. Choose Import and Backup, then Import Data from Another Browser.
3. Pick Chrome, keep Bookmarks ticked and finish. Firefox reads the Chrome profile directly.
4. Alternatively, in Chrome open the bookmark manager, use the menu, Export bookmarks, then in
   Firefox choose Import and Backup, Import Bookmarks from HTML.

## Import your passwords

1. In Firefox open `about:logins`, click the menu (three dots), then Import from Another Browser.
2. Pick Chrome and import. If it fails, in Chrome open `chrome://password-manager/settings`,
   choose Export passwords, and in Firefox use Import from a File (CSV).
3. Delete the exported CSV afterwards: it holds your passwords in plain text.

If you use a password manager such as Bitwarden, install its extension and skip this step.
History and cookies can be imported from the same Import Data from Another Browser dialog.

## Settings equivalents

| Chrome | Firefox |
| --- | --- |
| Settings (`chrome://settings`) | Settings (`about:preferences`) |
| Google account sync | Firefox account sync: Settings, Sync |
| On startup: continue where you left off | Settings, General, Startup: Open previous windows and tabs |
| Appearance: show home button, bookmarks bar | Settings, Home; View, Toolbars, Bookmarks Toolbar |
| Default search engine | Settings, Search, Default Search Engine |
| Autofill and passwords | Settings, Privacy and Security, Logins and Passwords; Autofill |
| Privacy: block third-party cookies | Settings, Privacy and Security, Enhanced Tracking Protection |
| Site settings (permissions) | Settings, Privacy and Security, Permissions; or the padlock in the address bar |
| Clear browsing data | Settings, Privacy and Security, Cookies and Site Data, Clear Data; or Ctrl+Shift+Delete |
| Languages and spell check | Settings, General, Language |
| Downloads location | Settings, General, Files and Applications, Downloads |
| Extensions (`chrome://extensions`) | Add-ons and themes (`about:addons`, Ctrl+Shift+A) |
| Flags (`chrome://flags`) | `about:config` |
| Task manager | `about:processes` |
| Install site as an app | See [web apps](features/web-apps.md) |

## Extensions

Firefox uses its own add-on store, and many Chrome extensions exist there under the same
name. uBlock Origin is notable: Chrome now only supports the reduced "Lite" version,
while Firefox keeps the full one.

{{extensions}}
