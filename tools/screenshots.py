"""Generate the documentation screenshots with throwaway Firefox profiles.

Runs a real Firefox in a virtual X display (Xvfb), once with a stock profile and once with the
Chrome-parity preset installed, drives it over Marionette and grabs the screen with ffmpeg.
Firefox is run from a private copy of its install directory, so that an autoconfig already
installed on this machine does not leak into the stock shots. Nothing touches your real
profile or install. Needs: firefox, Xvfb, ffmpeg, xdotool, Python 3.11+.

    python3 tools/screenshots.py            # all shots into docs/screenshots/<feature>/
    python3 tools/screenshots.py tabs       # only shots whose name matches
"""
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "screenshots"
DISPLAY = ":97"
SIZE = (960, 520)
PORT = 2828
FIREFOX_DIR = Path(os.environ.get("FIREFOX_INSTALL_DIR", "/usr/lib/firefox"))


class Marionette:
    def __init__(self, port):
        for _ in range(100):
            try:
                self.sock = socket.create_connection(("127.0.0.1", port))
                break
            except OSError:
                time.sleep(0.3)
        else:
            raise RuntimeError("Marionette did not start")
        self.n = 0
        self._read()
        self.call("WebDriver:NewSession", {"capabilities": {}})

    def _read(self):
        head = b""
        while not head.endswith(b":"):
            head += self.sock.recv(1)
        size = int(head[:-1])
        data = b""
        while len(data) < size:
            data += self.sock.recv(size - len(data))
        return json.loads(data)

    def call(self, name, params=None):
        self.n += 1
        body = json.dumps([0, self.n, name, params or {}]).encode()
        self.sock.sendall(str(len(body)).encode() + b":" + body)
        while True:
            msg = self._read()
            if isinstance(msg, list) and msg[1] == self.n:
                if msg[2]:
                    raise RuntimeError(f"{name}: {msg[2]}")
                return msg[3]

    def chrome(self, script, args=None):
        r = self.call("WebDriver:ExecuteScript", {"script": script, "args": args or []})
        return r.get("value") if isinstance(r, dict) else r


class Site(http.server.SimpleHTTPRequestHandler):
    """Tiny local site: pages with a coloured favicon and optional autoplaying audio."""
    def log_message(self, *a):
        pass

    def do_GET(self):
        name = self.path.strip("/").split("?")[0] or "index"
        if name == "go":  # a URL that redirects, as gmail.com does
            self.send_response(301)
            self.send_header("Location", "/mail")
            self.end_headers()
            return
        if name.endswith(".svg"):
            colour = {"docs": "#1a73e8", "news": "#d93025", "video": "#188038", "mail": "#f9ab00",
                      "code": "#111111", "code-dark": "#ffffff"}.get(name[:-4], "#888")
            body = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><circle cx="8" cy="8" r="8" fill="{colour}"/></svg>'.encode()
            ctype = "image/svg+xml"
        else:
            audio = '<audio autoplay loop src="/tone.wav"></audio>' if name == "video" else ""
            body = (f'<!doctype html><title>{name.capitalize()} example</title><link rel="icon" href="/{name}.svg">'
                    f'<body style="font:20px sans-serif;padding:2em;background:#fff;color:#222">{name.capitalize()} example{audio}').encode()
            if name == "code":  # swaps in its dark-theme icon after load, as GitHub does
                body += (b'<script>onload = () => setTimeout(() => '
                         b'document.querySelector("link").href = "/code-dark.svg", 500)</script>')
            ctype = "text/html"
        if name == "tone.wav":
            import math, struct
            frames = b"".join(struct.pack("<h", int(8000 * math.sin(i / 8))) for i in range(44100))
            body = (b"RIFF" + struct.pack("<I", 36 + len(frames)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 44100, 88200, 2, 16)
                    + b"data" + struct.pack("<I", len(frames)) + frames)
            ctype = "audio/wav"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def grab(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "x11grab", "-video_size", f"{SIZE[0]}x{SIZE[1]}",
                    "-i", DISPLAY, "-frames:v", "1", str(path)], check=True)


def copy_firefox(tmp: Path) -> Path:
    install = tmp / "firefox"
    shutil.copytree(FIREFOX_DIR, install)
    for name in ("mozilla.cfg", "defaults/pref/autoconfig.js"):
        (install / name).unlink(missing_ok=True)
    return install


def make_profile(tmp: Path, customized: bool, install: Path) -> Path:
    profile = tmp / ("custom" if customized else "default")
    profile.mkdir()
    (profile / "user.js").write_text(
        'user_pref("marionette.port", %d);\nuser_pref("browser.shell.checkDefaultBrowser", false);\n'
        'user_pref("browser.aboutwelcome.enabled", false);\nuser_pref("datareporting.policy.dataSubmissionEnabled", false);\n'
        'user_pref("browser.startup.homepage_override.mstone", "ignore");\nuser_pref("browser.tabs.warnOnClose", false);\n'
        'user_pref("media.autoplay.default", 5);\nuser_pref("media.autoplay.blocking_policy", 2);\n'
        'user_pref("browser.urlbar.suggest.quicksuggest.sponsored", false);\n'
        'user_pref("startup.homepage_welcome_url", "");\n' % PORT)
    if customized:
        (tmp / "config.toml").write_text('extends = "chrome-parity"\n[features]\ngamma22-colors = false\nrestore-session = false\n'
                                         'web-apps = false\n')
        env = dict(os.environ, HOME=str(tmp / "home"), XDG_DATA_HOME=str(tmp / "home/share"),
                   XDG_CONFIG_HOME=str(tmp / "home/config"), FIREFOX_CUSTOM_DATA_DIR=str(tmp / "data"))
        subprocess.run([sys.executable, "-m", "firefox_custom", "install", "--config", str(tmp / "config.toml"),
                        "--profile", str(profile), "--install-dir", str(install), "--allow-running"],
                       cwd=ROOT, env=env, check=True, capture_output=True)
    return profile


def run_variant(customized: bool, wanted):
    tag = "firefox-customized" if customized else "firefox-default"
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        install = copy_firefox(tmp)
        profile = make_profile(tmp, customized, install)
        env = dict(os.environ, DISPLAY=DISPLAY, HOME=str(tmp / "ffhome"), MOZ_ENABLE_WAYLAND="0", MOZ_REMOTE_ALLOW_SYSTEM_ACCESS="1", GDK_BACKEND="x11")
        (tmp / "ffhome").mkdir()
        ff = subprocess.Popen([str(install / "firefox"), "-no-remote", "-marionette", "-profile", str(profile), "about:blank"],
                              env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            m = Marionette(PORT)
            m.call("WebDriver:SetWindowRect", {"x": 0, "y": 0, "width": SIZE[0], "height": SIZE[1]})
            m.call("Marionette:SetContext", {"value": "chrome"})
            time.sleep(2)
            base = "http://127.0.0.1:%d" % SITE_PORT
            for name, shot in SHOTS.items():
                if wanted and not any(w in name for w in wanted):
                    continue
                shot(m, base, grab_to=lambda feature, tag=tag: grab(OUT / feature / f"{tag}.png"))
        finally:
            ff.terminate()
            ff.wait(timeout=20)
            shutil.rmtree(profile, ignore_errors=True)


def wait_loaded(m, n):
    for _ in range(60):
        if m.chrome("return gBrowser.tabs.length") >= n and not m.chrome("return gBrowser.selectedBrowser.webProgress.isLoadingDocument"):
            break
        time.sleep(0.3)
    time.sleep(1.5)


def open_tabs(m, base, pages, pin=()):
    m.chrome("const keep = gBrowser.addTab('about:blank', {triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal()});"
             "for (const t of [...gBrowser.tabs]) if (t !== keep) { t.pinned && gBrowser.unpinTab(t); gBrowser.removeTab(t); } return 1")
    for i, p in enumerate(pages):
        m.chrome(f"gBrowser.selectedTab = gBrowser.addTab('{base}/{p}', {{triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal()}}); return 1")
        time.sleep(1)
        if p in pin:
            m.chrome("gBrowser.pinTab(gBrowser.selectedTab); return 1")
    m.chrome("const b = gBrowser.tabs.find(t => t.linkedBrowser.currentURI.spec == 'about:blank'); b && gBrowser.removeTab(b);"
             "document.documentElement.removeAttribute('remotecontrol'); return 1")
    wait_loaded(m, len(pages))


def shot_tabs(m, base, grab_to):
    open_tabs(m, base, ["docs", "mail", "news", "index"], pin=("docs", "mail"))
    m.chrome("gBrowser.selectedTab = gBrowser.tabs[2]; return 1")
    time.sleep(1)
    grab_to("pinned-tab-width")


def shot_context(m, base, grab_to):
    open_tabs(m, base, ["docs"])
    m.chrome("gBrowser.selectedTab = gBrowser.tabs[gBrowser.tabs.length - 1]; return 1")
    time.sleep(1)
    subprocess.run(["xdotool", "mousemove", "300", "300", "click", "3"], env=dict(os.environ, DISPLAY=DISPLAY), check=True)
    time.sleep(1.5)
    grab_to("context-menus")
    subprocess.run(["xdotool", "key", "Escape"], env=dict(os.environ, DISPLAY=DISPLAY), check=True)


def shot_newtab(m, base, grab_to):
    open_tabs(m, base, ["docs"])
    m.chrome("gBrowser.selectedTab = gBrowser.addTab('about:newtab', {triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal()}); return 1")
    time.sleep(4)
    grab_to("clean-new-tab")


def type_address(text):
    env = dict(os.environ, DISPLAY=DISPLAY)
    subprocess.run(["xdotool", "key", "ctrl+l"], env=env, check=True)
    subprocess.run(["xdotool", "type", "--delay", "120", text], env=env, check=True)
    time.sleep(2.5)


def shot_after_visit(m, base, grab_to, page, feature):
    """Visit a page, close it, then type its address in a new tab."""
    open_tabs(m, base, [page])
    time.sleep(3)
    open_tabs(m, base, ["docs"])
    m.chrome("gBrowser.selectedTab = gBrowser.addTab('about:blank', {triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal()}); return 1")
    time.sleep(1)
    type_address("127.0.0.1:%d/%s" % (SITE_PORT, page))
    grab_to(feature)
    subprocess.run(["xdotool", "key", "Escape", "Escape"], env=dict(os.environ, DISPLAY=DISPLAY), check=True)


def shot_learned(m, base, grab_to):
    """A page visited as a habit (12 visits over 6 days) completes from its first letters, with its title."""
    m.chrome("const day = 864e5, now = Date.now(); const visits = [];"
             "for (let d = 1; d <= 6; d++) for (let i = 0; i < 2; i++) visits.push({date: new Date(now - d * day - i * 36e5)});"
             "return PlacesUtils.history.insertMany([{url: arguments[0] + '/docs', title: 'Docs example', visits}]).then(() => 1)",
             [base])
    open_tabs(m, base, ["news"])
    m.chrome("gBrowser.selectedTab = gBrowser.addTab('about:blank', {triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal()}); return 1")
    time.sleep(1)
    type_address("doc")
    grab_to("learned-top-result")
    subprocess.run(["xdotool", "key", "Escape", "Escape"], env=dict(os.environ, DISPLAY=DISPLAY), check=True)


def shot_redirect(m, base, grab_to):
    shot_after_visit(m, base, grab_to, "go", "address-bar-favicon")


def shot_swap(m, base, grab_to):
    shot_after_visit(m, base, grab_to, "code", "latest-favicon")


def run_chrome(wanted):
    """Chrome reference shots (context menu, address bar) driven with xdotool only."""
    if not shutil.which("google-chrome"):
        return
    env = dict(os.environ, DISPLAY=DISPLAY)
    base = "http://127.0.0.1:%d" % SITE_PORT
    for name, feature in (("context", "context-menus"), ("redirect", "address-bar-favicon"), ("swap", "latest-favicon"),
                          ("tabs", "pinned-tab-width")):
        if wanted and not any(w in name for w in wanted):
            continue
        with tempfile.TemporaryDirectory() as t:
            urls = [f"{base}/docs"] if name == "context" else [f"{base}/docs", f"{base}/mail", f"{base}/news", f"{base}/index"] if name == "tabs" else [f"{base}/{'go' if name == 'redirect' else 'code'}"]
            chrome = subprocess.Popen(["google-chrome", f"--user-data-dir={t}", "--no-first-run", "--no-default-browser-check",
                                       "--ozone-platform=x11", "--force-dark-mode", "--window-position=0,0",
                                       f"--window-size={SIZE[0]},{SIZE[1]}", "--disable-features=Translate", *urls],
                                      env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                time.sleep(7)
                if name == "context":
                    subprocess.run(["xdotool", "mousemove", "300", "300", "click", "3"], env=env, check=True)
                elif name == "newtab":
                    subprocess.run(["xdotool", "key", "ctrl+t"], env=env, check=True)
                elif name == "tabs":
                    for x in (60, 150):  # pin the first two tabs from the tab context menu
                        subprocess.run(["xdotool", "mousemove", str(x), "20", "click", "3"], env=env, check=True)
                        time.sleep(1)
                        subprocess.run(["xdotool", "mousemove_relative", "50", "209", "click", "1"], env=env, check=True)
                        time.sleep(1)
                    subprocess.run(["xdotool", "mousemove", "500", "300", "click", "1"], env=env, check=True)
                else:
                    subprocess.run(["xdotool", "key", "ctrl+t"], env=env, check=True)
                    time.sleep(1)
                    page = "go" if name == "redirect" else "code"
                    subprocess.run(["xdotool", "type", "--delay", "120", "127.0.0.1:%d/%s" % (SITE_PORT, page)], env=env, check=True)
                time.sleep(2.5)
                grab(OUT / feature / "chrome.png")
            finally:
                chrome.terminate()
                chrome.wait(timeout=20)


SHOTS = {"tabs": shot_tabs, "context": shot_context, "redirect": shot_redirect, "swap": shot_swap,
         "learned": shot_learned}
SITE_PORT = 0


def main():
    global SITE_PORT
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    SITE_PORT = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    xvfb = subprocess.Popen(["Xvfb", DISPLAY, "-screen", "0", f"{SIZE[0]}x{SIZE[1]}x24"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    try:
        for customized in (False, True):
            run_variant(customized, sys.argv[1:])
        run_chrome(sys.argv[1:])
    finally:
        xvfb.terminate()


if __name__ == "__main__":
    main()
