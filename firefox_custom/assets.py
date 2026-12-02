"""Assets layer: files generated into the user data directory (such as the ICC profile).

Assets are generated at install time, so nothing binary is shipped. Which files
we own is remembered in a small state file, so a later install, a disabled
feature or an uninstall removes exactly what we wrote.
"""
import json
import os
import struct
import sys
from pathlib import Path

STATE_NAME = "firefox-custom-assets.json"
RESTORE_NAME = "firefox-custom-assets-restore.json"  # foreign files we replaced -> their backup


def data_dir() -> Path:
    """User data directory (FIREFOX_CUSTOM_DATA_DIR, then XDG_DATA_HOME, then ~/.local/share)."""
    override = os.environ.get("FIREFOX_CUSTOM_DATA_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(base)


def _fixed(v: float) -> bytes:
    return struct.pack(">i", round(v * 65536))


def _xyz(x: float, y: float, z: float) -> bytes:
    return b"XYZ \0\0\0\0" + _fixed(x) + _fixed(y) + _fixed(z)


def _desc(s: str) -> bytes:
    a = s.encode("ascii") + b"\0"
    return b"desc\0\0\0\0" + struct.pack(">I", len(a)) + a + b"\0" * (4 + 4 + 2 + 1 + 67)


def gamma22_icc() -> bytes:
    """A minimal ICC v2 display profile: sRGB primaries, pure gamma 2.2 (deterministic)."""
    curve = b"curv\0\0\0\0" + struct.pack(">IH", 1, round(2.2 * 256))
    tags = [
        (b"desc", _desc("sRGB primaries, gamma 2.2")),
        (b"cprt", b"text\0\0\0\0Public domain\0"),
        (b"wtpt", _xyz(0.9505, 1.0, 1.0891)),
        # sRGB colorants, adapted to the D50 profile connection space
        (b"rXYZ", _xyz(0.43607, 0.22249, 0.01392)),
        (b"gXYZ", _xyz(0.38515, 0.71687, 0.09710)),
        (b"bXYZ", _xyz(0.14307, 0.06061, 0.71410)),
        (b"rTRC", curve), (b"gTRC", curve), (b"bTRC", curve),
    ]
    offset = 128 + 4 + 12 * len(tags)
    table, body = struct.pack(">I", len(tags)), b""
    for sig, tag in tags:
        table += sig + struct.pack(">II", offset + len(body), len(tag))
        body += tag + b"\0" * (-len(tag) % 4)
    size = offset + len(body)
    header = (struct.pack(">I4sI4s4s4s", size, b"\0" * 4, 0x02400000, b"mntr", b"RGB ", b"XYZ ")
              + struct.pack(">6H", 2026, 11, 30, 0, 0, 0) + b"acsp" + b"\0" * 28
              + _fixed(0.9642) + _fixed(1.0) + _fixed(0.8249))
    header += b"\0" * (128 - len(header))
    return header + table + body


# asset name -> (folder under the data directory, generator)
ASSETS = {"srgb-gamma22-firefox.icc": ("icc", gamma22_icc)}


def asset_path(name: str) -> Path:
    return data_dir() / ASSETS[name][0] / name


def _state_path() -> Path:
    return data_dir() / STATE_NAME


def read_state() -> list:
    try:
        return json.loads(_state_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []


def _restore_path() -> Path:
    return data_dir() / RESTORE_NAME


def _read_restore() -> dict:
    try:
        return json.loads(_restore_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def apply(names: list, backup) -> None:
    """Make the data directory hold exactly the assets `names` (and no others of ours).

    `backup(path)` saves a file before it is replaced or removed and returns the copy.
    A foreign file we replace is put back once its asset is no longer wanted.
    """
    owned = read_state()
    replaced = _read_restore()
    wanted = {str(asset_path(n)): ASSETS[n][1] for n in names}
    for old in owned:
        if old not in wanted and Path(old).exists():
            backup(Path(old))
            Path(old).unlink()
    for path_str, generate in wanted.items():
        path, data = Path(path_str), generate()
        if path.exists():
            if path.read_bytes() == data:
                continue
            if path_str not in owned:
                replaced.setdefault(path_str, str(backup(path)))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    for path_str in [p for p in replaced if p not in wanted]:
        saved = Path(replaced.pop(path_str))
        if saved.exists():
            Path(path_str).parent.mkdir(parents=True, exist_ok=True)
            Path(path_str).write_bytes(saved.read_bytes())
    if replaced:
        _restore_path().parent.mkdir(parents=True, exist_ok=True)
        _restore_path().write_text(json.dumps(replaced), encoding="utf-8")
    elif _restore_path().exists():
        _restore_path().unlink()
    if wanted:
        _state_path().parent.mkdir(parents=True, exist_ok=True)
        _state_path().write_text(json.dumps(sorted(wanted)), encoding="utf-8")
    elif _state_path().exists():
        _state_path().unlink()
