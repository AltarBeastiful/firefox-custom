# Switching from Chrome to Firefox

This guide is for people leaving Chrome. It covers where your shortcuts, data and
settings went, and which extensions replace the ones you used. Install the
customizations with `python3 -m firefox_custom install` to make Firefox look and
behave closer to Chrome; see the [feature catalogue](features/index.md) for what each
feature changes.

Visual feature pages carry a Chrome / Firefox default / Firefox customized screenshot
trio. The slots are placeholders for now and are filled in a later pass.

## Shortcuts that open a different page

Most shortcuts are identical. These open a different kind of page in Firefox. On macOS use Cmd instead of Ctrl.

| Action | Chrome | Firefox |
| --- | --- | --- |
| Bookmark manager | Ctrl+Shift+O | Ctrl+Shift+O (Library) |
| History | Ctrl+H | Ctrl+H (sidebar), Ctrl+Shift+H (Library) |
| Downloads | Ctrl+J | Ctrl+J (Ctrl+Shift+Y opens the Library) |
| Task manager | Shift+Esc | Shift+Esc (about:processes) |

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

## Extensions

Firefox uses its own add-on store, and many Chrome extensions exist there under the same
name. uBlock Origin is notable: Chrome now only supports the reduced "Lite" version,
while Firefox keeps the full one.

{{extensions}}
