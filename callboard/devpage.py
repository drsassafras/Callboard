"""What the dev tools' own pages share (callboard/style.py's review page, callboard/devui.py's callboard
page): their colours, light and dark, and their tab icon (callboard's stage: icons), so they look like one set of tools. Not the app's look: the app's pages are the style guide's. And how their
servers answer: to the browser that opened the address they printed only (Session), with the same headers (send): the
shared standard's (callboard/secureheaders.py: MyStandards' library, callboard's own copy)."""

from callboard import memo, routes, safewrites, secureheaders

# The Trusted Types policy a dev page's script makes, the one way it hands the page HTML (devui.html, style.py's review
# page: each makes it once, by this name)
POLICY = "callboard"
# And the theme kit's own (Dionysus's theme.js and decor.js, which the pages wear: callboard/themekit.py): the one its
# script loads the decorations' script through, and the one that script hands its drawings to the page through
KIT_POLICIES = ("dionysus-decor", "dionysus-theme")

LIGHT = ("--bg:#f4f4f1;--card:#fff;--ink:#1b1f1d;--mute:#5a625d;--line:#dcdcd6;--code:#f6f7f5;--before:#7f4205;"
         "--before-bg:#fbe8cf;--after:#155c37;--after-bg:#ddefe3;--gone:#8a1c14;--gone-bg:#f8d9d6")
DARK = ("--bg:#161917;--card:#1f2321;--ink:#e6e9e7;--mute:#a3aca6;--line:#343a37;--code:#272c29;--before:#f3c58e;"
        "--before-bg:#4a3213;--after:#9fdcb8;--after-bg:#173b28;--gone:#f2aaa3;--gone-bg:#4a1e1a;color-scheme:dark")
THEME = (":root{" + LIGHT + "}@media (prefers-color-scheme:dark){:root:not([data-theme=light]){" + DARK + "}}"
         ":root[data-theme=dark]{" + DARK + "}")
BASE = ("*{box-sizing:border-box}[hidden]{display:none!important}body{margin:0;background:var(--bg);color:var(--ink);"
        "font:15px/1.5 system-ui,sans-serif}")

ICONS = (16, 32, 48, 64, 128)   # (the sizes of the tab icon: callboard/icon-<px>.svg; 128 is the one for 128 and up)


def icons(name: str = "icon") -> str:
    """The tab icon each dev page has: callboard's stage (a curtain opening on a prompt, its footlights going to green),
    callboard/icon-<px>.svg, one <link> a size so the browser takes the one drawn for the size it shows (simpler the
    smaller it is: at 16 the lamps become the floor). In the page itself (data:, what each page's img-src lets in):
    nothing more to serve. ``name`` is another set drawn the same way, callboard/<name>-<px>.svg: "wardrobe-icon" is the
    Wardrobe's (the stage's curtains become a wardrobe's open doors, Before and After hanging inside)."""
    import base64
    import os
    here = os.path.dirname(os.path.abspath(__file__))
    out = []
    for px in ICONS:
        try:
            with open(os.path.join(here, f"{name}-{px}.svg"), "rb") as fh:
                svg = base64.b64encode(fh.read()).decode()
        except OSError:
            continue
        out.append(f'<link rel="icon" type="image/svg+xml" sizes="{px}x{px}" href="data:image/svg+xml;base64,{svg}">')
    return "".join(out)


def iconed(page: str) -> str:
    """A page with the tab icon (icons) at the start of its <head>, unless it has a tab icon of its own already (the
    Wardrobe's: icons("wardrobe-icon"))."""
    if '<link rel="icon"' in page[:page.find("</head>")]:
        return page
    return page.replace("<head>", "<head>" + icons(), 1)


# The Wardrobe's logo (callboard/style.py's review page): its tile (callboard/wardrobe-icon-128.svg) beside its name, "ward" and
# "robe" as callboard's "call" and "board", over a rail like callboard's stage edge, with three hangers in its footlights'
# colours, raised so the rail runs through them. Drawn with classes only (a dev page's CSP takes no style="...").
_HANGERS = "".join(
    f'<path d="M{x} 8.4V6.6A1.7 1.7 0 1 0 {x - 1.7} 4.9" fill="none" stroke="{c}" stroke-width="1.6" stroke-linecap="round"/>'
    f'<path d="M{x} 8.4L{x - 5.4} 13.4H{x + 5.4}Z" fill="none" stroke="{c}" stroke-width="1.9" stroke-linejoin="round"/>'
    for x, c in ((7, "#dc9a8c"), (22, "#ead795"), (37, "#3fb060")))
LOGO_CSS = (".wlogo{display:flex;align-items:flex-end;gap:10px;margin:0 0 20px;font-size:inherit}"
            ".wlogo .tile{display:block;flex:none}.wlogo .stage{display:flex;flex-direction:column;gap:3px;width:max-content}"
            ".wlogo .name{font-weight:700;font-size:23px;line-height:1.1;letter-spacing:-.2px;white-space:nowrap}"
            ".wlogo .b{color:#0f5e57}.wlogo .edge{position:relative;height:4px;border-radius:2px;background:#8a6a3c}"
            ".wlogo .edge svg{position:absolute;top:-7px;right:-4px;overflow:visible}"
            "@media (prefers-color-scheme:dark){:root:not([data-theme=light]) .wlogo .b{color:#3fa596}}"
            ":root[data-theme=dark] .wlogo .b{color:#3fa596}")


def wardrobe_tile() -> str:
    """The logo's tile (callboard/wardrobe-icon-128.svg), 40 px, as SVG in the page itself: no data: address, which the
    pages' Trusted Types policy (secureheaders.STRICT_HTML) refuses when the review page reads itself again; its
    metadata left out, its one id made the logo's own. "" when the file isn't there."""
    import os
    import re
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "wardrobe-icon-128.svg"), encoding="utf-8") as fh:
            svg = fh.read()
    except OSError:
        return ""
    svg = re.sub(r"<metadata>.*?</metadata>", "", svg, flags=re.S)
    svg = re.sub(r'\s+xmlns:\w+="[^"]*"', "", svg)
    svg = svg.replace('id="r"', 'id="wlogo-r"').replace("url(#r)", "url(#wlogo-r)")
    return re.sub(r'^<svg width="128" height="128"', '<svg class="tile" width="40" height="40" aria-hidden="true" focusable="false"', svg.strip(), count=1)


def wardrobe_logo() -> str:
    """The Wardrobe's logo, as the page's <h1> (its look: LOGO_CSS, in the page's own <style>)."""
    tile = wardrobe_tile()
    return (f'<h1 class="wlogo" aria-label="Wardrobe">{tile}<span class="stage"><span class="name">ward<span class="b">robe</span>'
            '</span><span class="edge" aria-hidden="true"><svg width="46" height="24" viewBox="0 0 46 24">'
            + _HANGERS + '</svg></span></span></h1>')


# ---------------------------------------------------------------- their servers (127.0.0.1, a port of their own)
def headers(nonce: str = "", img: str = "data:", page: bool = True) -> list[tuple[str, str]]:
    """What every response of a dev tool's page sends, the shared standard's (secureheaders): never framed (an Approve
    or Start button overlaid by another site's page), never sniffed, never kept, no other site's window or files let near
    it, every browser feature off, and a Content-Security-Policy that runs only the page's own script and styles (their
    nonce, this response's: no style="..." in its markup), loads nothing from anywhere else (but data: pictures, as the
    tab icon is: icons) and takes HTML from a script only through the pages' one Trusted Types policy (POLICY; and the theme kit's own two, KIT_POLICIES).
    ``page``: the response is a page (HTML); anything else (an answer, a file, a refusal's line) is sandboxed."""
    img = img if "data:" in img.split() else f"{img} data:"
    return secureheaders.headers(nonce, img=img.split(), font=("'self'",), connect=("'self'",), policies=(POLICY, *KIT_POLICIES), page=page)


def nonced(page: str, nonce: str) -> str:
    """A page with this response's nonce on each of its own <script> and <style> tags, and its stylesheet links."""
    return (page.replace("<script>", f'<script nonce="{nonce}">').replace("<style>", f'<style nonce="{nonce}">')
            .replace('<link rel="stylesheet"', f'<link rel="stylesheet" nonce="{nonce}"'))


class Session:
    """Who a dev tool's page is for: the browser that opened it. Its address carries a one-time code; the first visit
    with it gets a cookie (HttpOnly, SameSite=Strict) and every request after needs the cookie. So the page, and the
    token in it, go to that browser only: never to another program on this computer that merely asks with the right
    Host. A second visit with the code is refused, unless it's from the browser that has the cookie.

    The page is on a name of its own (<name>-<random>.localhost, this computer): cookies don't keep to a port, so on
    127.0.0.1 its cookie would go to every other server there too (another user's, say), but they do keep to a name.
    A browser that can't find that name gets 127.0.0.1 instead (opener's page tries the name first). The code is never
    on a command line nor in what a tool prints: the browser is sent a file only you can read (opener) that takes it there."""

    def __init__(self, name: str):
        """A page of the dev tools named ``name``: its code, its secret and a host name of its own."""
        import secrets
        self.name = name
        self.code = secrets.token_urlsafe(18)
        self.secret = secrets.token_urlsafe(32)
        self.host = f"{name}-{secrets.token_hex(8)}.localhost"
        self.used = False
        self.at = ""        # (the Host the browser came in by, once it has: the page's from then on)
        self.folder = ""    # (opener's, until the code is spent or the page closes)

    def cookie(self, port: int) -> str:
        """The name of the page's cookie at ``port``."""
        return f"{self.name}-{port}"   # (each page's its own name)

    def address(self, port: int, host: str = "") -> str:
        """The page's address, without its code: what a tool prints."""
        return f"http://{host or self.host}:{port}/"

    def url(self, port: int, host: str = "") -> str:
        """The page's address with its code: what the browser opens."""
        return f"{self.address(port, host)}?code={self.code}"

    def opener(self, port: int) -> str:
        """The file the browser is sent to: in a folder only you can open, only you can read it, and it takes the
        browser to the page — on its own name if the browser finds it (a tiny picture fetched from there first), else
        on 127.0.0.1. Removed once the code is spent (close, from serve's watch: the visit that spends it only reads)."""
        import json
        import os
        import tempfile
        self.folder = tempfile.mkdtemp(prefix=f"{self.name}-page-")   # (0700)
        path = os.path.join(self.folder, "open.html")
        named, loopback = self.url(port), self.url(port, "127.0.0.1")
        page = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Opening the page…</title></head><body>'
                '<p>Opening the page…</p><script>(function(){var done=false,go=function(u){if(!done){done=true;location.replace(u);}},'
                f'i=new Image();i.onload=function(){{go({json.dumps(named)});}};i.onerror=function(){{go({json.dumps(loopback)});}};'
                f'setTimeout(function(){{go({json.dumps(loopback)});}},4000);i.src={json.dumps(self.address(port) + "ping.png?t=")}+Date.now();'
                '})();</script></body></html>')
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(page)
        return path

    def fresh(self) -> None:
        """A new code, for the page opened again (serve's AGAIN): the last one's file gone, and the next visit with the
        new code let in as the first was (its file, like the first's, only you can read)."""
        import secrets
        self.close()
        self.code, self.used = secrets.token_urlsafe(18), False

    def close(self) -> None:
        """The opener's folder removed, where there is one."""
        import shutil
        if self.folder:
            shutil.rmtree(self.folder, ignore_errors=True)
            self.folder = ""

    def _hosts(self, port: int) -> tuple[str, ...]:
        return (self.at,) if self.at else (f"{self.host}:{port}", f"127.0.0.1:{port}")

    def ok(self, handler, port: int) -> bool:
        """Whether a request is from the page's browser: by the name it came in by (not another site's name pointed
        here), not sent by another site's page, and with the cookie."""
        import http.cookies
        import secrets
        h = handler.headers
        if not self.at or h.get("Host") != self.at or h.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
            return False
        try:
            jar = http.cookies.SimpleCookie(h.get("Cookie", ""))
        except http.cookies.CookieError:
            return False
        got = jar.get(self.cookie(port))
        return got is not None and secrets.compare_digest(got.value, self.secret)

    def enter(self, handler, port: int, query: str) -> str | None:
        """For a visit with the code: the Set-Cookie that lets this browser in (the code then spent), else None."""
        import secrets
        import urllib.parse
        code = (urllib.parse.parse_qs(query).get("code") or [""])[0]
        host = handler.headers.get("Host", "")
        if not code or host not in self._hosts(port) or not secrets.compare_digest(code, self.code):
            return None
        if self.used and not self.ok(handler, port):
            return None
        self.used, self.at = True, host   # (the code spent: its file goes, by the server's own watch, never by this read: safewrites)
        return f"{self.cookie(port)}={self.secret}; Path=/; HttpOnly; SameSite=Strict"


AGAIN = "CALLBOARD_PAGE_AGAIN"   # (the file whose being there asks a page that's up to open a tab again: serve)


def show(session: Session, port: int, open_browser: bool = True) -> str:
    """The page opened in the browser by way of session.opener's file (the code never on a command line); the file's
    path, to say (to open by hand when no browser opened)."""
    import pathlib
    import webbrowser
    path = session.opener(port)
    if open_browser:
        webbrowser.open(pathlib.Path(path).as_uri())
    return path


def reopen(path: str) -> None:
    """show's file (its path, as show gave it) opened in the browser again."""
    import pathlib
    import webbrowser
    webbrowser.open(pathlib.Path(path).as_uri())


def private(path: str):
    """A log a dev tool's page writes (what it says while it's open), for you alone to read: 0600, made or not."""
    import os
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)
    return os.fdopen(fd, "w", encoding="utf-8", buffering=1)


REFUSED = (b"This page is for the browser that opened the address its command printed (that address works once). "
           b"To open it again, run the command again.\n")


def send(handler, code: int, body: bytes, ctype: str, nonce: str = "", img: str = "data:",
         more: list[tuple[str, str]] | None = None) -> None:
    """A response of a dev tool's page, with what every one sends (headers)."""
    handler.send_response(code)
    handler.send_header("Content-Type", ctype)
    handler.send_header("Content-Length", str(len(body)))
    for k, v in headers(nonce, img, page=ctype.split(";")[0].strip().lower() == "text/html") + list(more or []):
        handler.send_header(k, v)
    handler.end_headers()
    handler.wfile.write(body)


# (a 1×1 transparent PNG: what opener's page fetches to see whether the browser finds the page's own name)
PING = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
                     "0000000b4944415478da636000020000050001e9fadcd80000000049454e44ae426082")


def entry(handler, session: Session, port: int, where: str, query: str) -> bool:
    """opener's picture, or a visit with the one-time code, answered (True): the cookie and on to the page, or refused;
    False for any other request, for the page's own checks (session.ok). On to the page by a page of its own, not a
    redirect: the visit comes from opener's file, another site to the browser, and a SameSite=Strict cookie isn't sent
    on the way on from there; from the page's own address it is."""
    import secrets
    import urllib.parse
    if where == "/ping.png":
        send(handler, 200, PING, "image/png")
        return True
    if where != "/" or "code" not in urllib.parse.parse_qs(query):
        return False
    cookie = session.enter(handler, port, query)
    if cookie is None and not session.ok(handler, port):
        send(handler, 403, REFUSED, "text/plain; charset=utf-8")
        return True
    nonce = secrets.token_urlsafe(18)
    on = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Opening the page…</title></head><body>'
          f'<p><a href="/">Open the page</a></p><script nonce="{nonce}">location.replace("/");</script></body></html>')
    send(handler, 200, on.encode(), "text/html; charset=utf-8", nonce, more=[("Set-Cookie", cookie)] if cookie else [])
    return True


# ---------------------------------------------------------------- the server itself
SLEPT = 60.0   # (seconds a page's watch can wake late before it counts as the computer having slept: serve)
TOKEN = "X-Page-Token"   # noqa: S105 — (the header a page's own script sends with each request: the token the page was served with)


def beat(token: str, every: float) -> str:
    """The script a page runs while it's open: each tab beats (/alive) every ``every`` seconds (and when it comes back in
    front) and says goodbye as it goes (/bye), so its server stops once the last tab is closed. sendBeacon sends no
    headers, so the token's in the address. To place in the page's own <script>, where its token is known. A beat
    answered "stale" (serve's ``stale``) calls the page's pageStale(), one answered as usual its pageFresh(), one not answered
    its pageLost(), when it has them."""
    import json
    return ("(function(){var id=Math.random().toString(36).slice(2),q='?tab='+id+'&t='+encodeURIComponent(" + json.dumps(token) + ");"
            "var b=function(){fetch('/alive'+q,{method:'POST'}).then(function(r){if(r.status===200&&window.pageStale)pageStale();else if(r.status===204&&window.pageFresh)pageFresh();},"
            "function(){if(window.pageLost)pageLost();});};b();setInterval(b," + str(int(every * 1000)) + ");"
            "addEventListener('visibilitychange',function(){if(!document.hidden)b();});"
            "addEventListener('pagehide',function(){navigator.sendBeacon('/bye'+q);});})();")


WAIT = 90   # seconds a dev page waits on its server with nothing moving before it stops and says why (the slowest real
# step: a sample's demos given a minute to start, then Chromium's; every step after that says something within seconds)
STUCK_MAX = 16384   # (the most a page's stuck report may be: its route table's max says the same)


def trace() -> str:
    """The script a page that waits on its server runs first, to say why if it gives up: the last things it did
    (pageTrace(what)), the requests that failed or were refused (every fetch's), its script errors (pageTrace(what, true),
    and those the browser reports), and what its security policy stopped (securitypolicyviolation). pageGiveUp(what,
    token) sends them to the server (/stuck), which says them on the terminal and keeps them (serve). Each list its
    last ten, each line 300 characters at most: the report stays under STUCK_MAX."""
    return ("(function(){var T={events:[],failed:[],errors:[],policy:[]},cut=function(x){return String(x).slice(0,300);},"
            "keep=function(a,x){a.push(cut(x));if(a.length>10)a.shift();},at=function(){return new Date().toISOString().slice(11,19)+' ';};"
            "window.pageTrace=function(what,bad){keep(bad?T.errors:T.events,at()+what);};"
            "addEventListener('error',function(e){keep(T.errors,at()+(e.message||e.type)+(e.filename?' ('+e.filename+':'+e.lineno+')':''));});"
            "addEventListener('unhandledrejection',function(e){keep(T.errors,at()+'unhandled: '+(e.reason&&e.reason.message||e.reason));});"
            "addEventListener('securitypolicyviolation',function(e){keep(T.policy,at()+e.effectiveDirective+' stopped '+(e.blockedURI||'inline')"
            "+(e.sourceFile?' ('+e.sourceFile+':'+e.lineNumber+')':''));});"
            "var f=window.fetch;window.fetch=function(u,o){var w=at()+((o&&o.method)||'GET')+' '+String(u).split('?')[0];"
            "return f.apply(this,arguments).then(function(r){if(!r.ok)keep(T.failed,w+' '+r.status);return r;},"
            "function(e){keep(T.failed,w+' '+(e&&e.message||e));throw e;});};"
            "window.pageGiveUp=function(what,token){f('/stuck',{method:'POST',headers:{'Content-Type':'application/json','X-Page-Token':token},"
            "body:JSON.stringify({waiting:cut(what),page:location.pathname,events:T.events,failed:T.failed,errors:T.errors,policy:T.policy})})"
            ".catch(function(){});};})();")


def stuck_report(name: str, title: str, body: bytes) -> str:
    """What a page that gave up waiting sent (trace's pageGiveUp), as lines for the terminal, kept in a log file under
    the cache (each page's own, the newest report last): the lines, ending with where they're kept."""
    import datetime
    import json
    import os
    try:
        got = json.loads(body.decode("utf-8", "replace"))
    except ValueError:
        got = None
    if not isinstance(got, dict):
        raise ValueError("a stuck report: a JSON object")
    text = lambda x: str(x)[:300].replace("\n", " ")   # noqa: E731 — (each line as the page cut it, one line each)
    lines = [f"{title}: the page stopped waiting for {text(got.get('waiting', '?'))} (on {text(got.get('page', '/'))}). What its browser saw:"]
    for key, said in (("events", "last steps"), ("failed", "requests that failed or were refused"), ("errors", "script errors"),
                      ("policy", "what its security policy stopped")):
        raw = got.get(key)
        seen = raw if isinstance(raw, list) else []
        lines.append(f"  {said}:" + (" none" if not seen else ""))
        lines += [f"    {text(x)}" for x in seen[-10:]]
    from callboard import home
    log = os.path.join(home.cache(), "page-reports", f"{name}.log")
    try:
        os.makedirs(os.path.dirname(log), exist_ok=True)
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(datetime.datetime.now().isoformat(timespec="seconds") + "\n" + "\n".join(lines) + "\n\n")
        lines.append(f"  (kept in {log})")
    except OSError as e:
        lines.append(f"  (couldn't keep it in {log}: {e})")
    return "\n".join(lines)


TYPES = {".png": "image/png", ".svg": "image/svg+xml", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".json": "application/json", ".txt": "text/plain; charset=utf-8", ".html": "text/html; charset=utf-8", ".woff2": "font/woff2"}


def _all_declared(name: str, table: routes.Table, routes_get: dict, routes_post: dict) -> None:
    """Every route handed to the page in its table: a route answered that it doesn't declare is a fault of the tool's
    own, found as it starts (ValueError)."""
    for method, handed in (("GET", routes_get), ("POST", routes_post)):
        for path in handed:
            if table.entry(method, path)[0] is None:
                raise ValueError(f"{name}: {method} {path} is answered and isn't in the page's table of routes: declare it there")


def _reopen_unless_back(ended, lock, tabs: dict[str, list], opened: str) -> None:
    """Back on its old address: a tab still open reconnects within seconds; if none does, one is opened."""
    if not ended.wait(10.0):
        with lock:
            none = not tabs
        if none:
            reopen(opened)


def _answer_json(h, fn, q, title: str) -> None:
    """What ``fn`` of the request's ``q`` returns, answered as JSON: a ValueError or OSError it raises as a 400 with its
    message, and a fault in the tool's own code as a 500 that says what it was — never a dropped connection. Left to
    http.server, the connection closes with no answer at all, and the page can't tell that from a server that's gone
    ("Failed to fetch": "isn't answering"). Answered, the page says what went wrong."""
    import json
    try:
        got = fn(q)
        body = json.dumps(got, default=str).encode()
    except (ValueError, OSError) as e:
        return h._send(400, json.dumps({"error": str(e)}).encode(), "application/json")
    except Exception as e:   # noqa: BLE001 — (a fault in the tool's own code: answered, never a dropped connection)
        import traceback
        traceback.print_exc()
        return h._send(500, json.dumps({"error": f"{title} hit a fault answering this ({type(e).__name__}: {e}); "
                                                 "what it printed says more"}).encode(), "application/json")
    h._send(200, body, "application/json")
    return None


def _all_closed(tabs: dict[str, list], now: float, gone: tuple[float, float]) -> bool:
    """Whether the page had tabs and every one is closed (the lock held): ``gone``'s first time past its goodbye, or its
    second without a beat."""
    open_ = [t for t, (beat_, bye) in tabs.items() if ((now - bye < gone[0]) if bye else (now - beat_ < gone[1]))]
    return bool(tabs) and not open_


def _policy_report(h, title: str, reports) -> None:
    """The page's browser's own report of something the page did that its policy stopped (secureheaders.REPORTS):
    said on the terminal (a few a minute, the rest counted). No token of the page's goes with a report: the page's
    browser alone is asked for."""
    import sys
    if not h._host_ok():
        return h._send(403, b"", "text/plain")
    line = reports.take(h.asked.body if isinstance(h.asked.body, bytes) else b"")
    if line:
        print(f"{title}: the page's browser reports its policy stopped something: {line}", file=sys.stderr, flush=True)
    return h._send(204, b"", "text/plain")


def _stuck(h, name: str, title: str) -> None:
    """The page gave up waiting: trace's report of why, said on the terminal and kept."""
    import sys
    if not h._host_ok() or not h._token_ok():
        return h._send(403, b"", "text/plain")
    try:
        said = stuck_report(name, title, h.asked.body if isinstance(h.asked.body, bytes) else b"")
    except ValueError as e:
        return h._send(400, str(e).encode(), "text/plain; charset=utf-8")
    print(said, file=sys.stderr, flush=True)
    return h._send(204, b"", "text/plain")


def _beat(tabs: dict[str, list], tab: str, alive: bool) -> None:
    """A tab's beat (``alive``) or goodbye, kept as its last (the lock held): a beat after a goodbye is a reload."""
    import time
    seen = tabs.setdefault(tab, [time.time(), None])
    seen[0 if alive else 1] = time.time()
    if alive:
        seen[1] = None


def _send_file(h, name: str, path: str) -> None:
    """One of the page's files (a picture of the sample, say), sent as it is; 404 where it can't be read."""
    import os
    try:
        with open(path, "rb") as f:
            body = f.read()
    except OSError:
        return h._send(404, b"", "text/plain")
    return h._send(200, body, TYPES.get(os.path.splitext(name)[1].lower(), "application/octet-stream"))


def _woke(tabs: dict[str, list]) -> float:
    """The computer slept, so no tab could beat, nor anyone use the page, meanwhile: each open tab given its time to
    beat again, as from now (the lock held). Now, the page's last use."""
    import time
    woke = time.time()
    for seen in tabs.values():
        if seen[1] is None:
            seen[0] = woke
    return woke


def _asked_again(again: str, title: str) -> None:
    """Its page opened again as asked: the file that asked removed, to say so."""
    import os
    try:
        os.remove(again)
    except OSError:
        pass
    print(f"The {title} page asked for again: opened in a tab.", flush=True)


def serve(name: str, html, routes_get: dict | None = None, routes_post: dict | None = None, *, files: dict[str, str] | None = None,
          title: str = "", note: str = "Ctrl-C to stop", img: str = "data:", gone: tuple[float, float] = (3.0, 10.0),
          idle: tuple[float, str] | None = None, busy=None, port: int = 0, open_browser: bool = True, ready=None,
          ended=None, linger: float = 0.0, stale=None, kept: dict | None = None, keep=None, table: routes.Table,
          slept: float | None = None) -> None:
    """A dev tool's page, served on 127.0.0.1 (a port of its own) to the browser that opened the address it printed
    (Session: its one-time code, its cookie, its own name), until the page is closed, Ctrl-C, or ``ended`` is set.

    ``html(token)`` is the page (its own script sends the token in the X-Page-Token header, and beats: beat); each response's
    nonce is put on its <script> and <style> tags (nonced), and the dev pages' tab icon in its <head> (iconed). ``routes_get`` map a path to a function of the address's
    query (a dict of its first values), ``routes_post`` to one of the request's JSON body; what one returns goes back as
    JSON, and a ValueError or OSError it raises as a 400 with its message. ``files`` map a name to a file served as it
    is (a picture of the sample, say). ``gone`` is how long after a tab's goodbye (a reload comes back sooner) and
    how long without any tab's beat the page counts as closed; ``busy()`` true keeps it up all the same (an audit
    running); ``idle`` is (seconds, the command that opens it again) to close it unused — the beats don't count as using
    it. A computer that slept (the watch woken SLEPT s late) counts as neither: each open tab, and its use, start again
    from waking, so a page whose server slept with it finds it still there (``slept``: those seconds, SLEPT unless given). ``ready(server, url, token)`` is told once it's up (the url with its code: for a test's browser). ``linger``:
    how long it stays up once its last tab is closed (a tab opened again meanwhile finds it still there). ``stale()``
    true answers each beat "stale": the page's code changed since the server started, and the page says to start it
    again. ``kept`` (port, host, secret, token, at) brings it back on the address and keys it had (a tab still open
    reconnects by itself; no new tab is opened unless none does within seconds) — unless that port's taken now, then a
    fresh address — and ``keep(info)`` is told the address and keys to keep, as they're set. The file the environment's
    CALLBOARD_PAGE_AGAIN (AGAIN) names, once it's there, asks it to open its page in a tab again (the callboard UI's
    button pressed while it's up, its last tab maybe just closed): it does, with a code of its own (Session.fresh), stays
    up for the tab, and removes the file to say so; once it's closing, it leaves the file be. ``table`` (routes.load) is
    everything the page can be asked: each route and each input it takes; what it doesn't declare is refused at the
    door (a route that isn't there 404, an input that isn't declared or doesn't fit 400), before any of this runs."""
    import http.server
    import json
    import os
    import secrets
    import threading
    import time
    title = title or name
    if kept and port and kept.get("port") != port:
        kept = None
    token = kept["token"] if kept else secrets.token_urlsafe(24)
    session = Session(name)
    if kept:
        session.host, session.secret, session.at = kept["host"], kept["secret"], str(kept.get("at", ""))
    # (files: the caller's own dict, looked in at each request — one it adds to as it goes, review's while its sample's made)
    routes_get, routes_post, files = routes_get or {}, routes_post or {}, files if files is not None else {}
    # (the page's table is the whole of what it can be asked: a route handed here that it doesn't declare is a fault of
    # the tool's own, found as it starts — routes)
    _all_declared(name, table, routes_get, routes_post)

    def kept_now() -> dict:
        return {"port": port, "host": session.host, "secret": session.secret, "token": token, "at": session.at}
    lock = threading.Lock()
    used = [time.time()]
    ended = ended if ended is not None else threading.Event()
    tabs: dict[str, list] = {}   # each open tab's page: [its last beat, when it said goodbye (or None)]

    reports = secureheaders.Reports()   # (what the page's browser reports of its policy: a few a minute said, the rest counted)

    @secureheaders.quiet("Callboard")   # (no answer says what serves it: no Python, no version, no stock error page)
    @routes.handler(table)   # (asked of the page's table first: what it doesn't declare is refused before any of this runs)
    @safewrites.handler   # (each request said, so a read that writes is caught: safewrites)
    class Handler(http.server.BaseHTTPRequestHandler):
        asked: routes.Asked   # (what the door checked of the request: set by it before any method here runs)

        def log_message(self, format, *args):   # noqa: A002  (quiet: the tool says what matters on the terminal)
            pass

        def _host_ok(self) -> bool:   # (the page's browser: this computer's name, its cookie)
            return session.ok(self, port)

        def _token_ok(self) -> bool:
            return secrets.compare_digest(self.headers.get(TOKEN, ""), token)

        def _send(self, code: int, body: bytes, ctype: str, nonce: str = "") -> None:
            send(self, code, body, ctype, nonce, img=img)

        def routes_refused(self, status: int, message: str) -> None:   # (the door's refusal, with the page's own headers)
            self._send(status, json.dumps({"error": message}).encode(), "application/json")

        def _json(self, fn, q) -> None:
            return _answer_json(self, fn, q, title)

        def do_GET(self):
            used[0] = time.time()
            where, _, query = self.path.partition("?")
            if entry(self, session, port, where, query):
                if keep and session.at:
                    keep(kept_now())
                return None
            if not self._host_ok():
                return self._send(403, REFUSED, "text/plain; charset=utf-8")
            if where == "/":
                nonce = secrets.token_urlsafe(18)   # (this response's: its own script and style run, nothing else)
                return self._send(200, nonced(iconed(html(token)), nonce).encode(), "text/html; charset=utf-8", nonce)
            name = where.lstrip("/")
            if name in files:
                return _send_file(self, name, files[name])
            if where not in routes_get or not self._token_ok():
                return self._send(404 if where not in routes_get else 403, b"", "text/plain")
            with safewrites.allowed("read", "the dev pages' reads ask git and the tools what is there, with commands that only read"):
                self._json(routes_get[where], dict(self.asked.query))
            return None

        def do_POST(self):
            where, _, _query = self.path.partition("?")
            if where == "/csp-report":   # (secureheaders.REPORTS: the browser's own report of something the page did that its policy stopped: said on the terminal. No token of the page's goes with a report: the page's browser alone is asked for)
                return _policy_report(self, title, reports)
            if where == "/stuck":   # (the page gave up waiting: trace's report of why, said on the terminal and kept)
                return _stuck(self, name, title)
            if where in ("/alive", "/bye"):   # (a tab's beat or goodbye: not a use of it, for idle's limit)
                tab, t = self.asked.query.get("tab", ""), self.asked.query.get("t", "")
                if not self._host_ok() or not tab or not secrets.compare_digest(t, token):
                    return self._send(403, b"", "text/plain")
                with lock:
                    _beat(tabs, tab, where == "/alive")
                if where == "/alive" and stale and stale():   # (the server runs old code: the page says to start it again)
                    return self._send(200, b"stale", "text/plain")
                return self._send(204, b"", "text/plain")
            used[0] = time.time()
            if not self._host_ok() or not self._token_ok() or where not in routes_post:
                return self._send(403, b"", "text/plain")
            memo.wrote()   # (a read under way from before it isn't taken for one during it, nor one begun during it for
            try:           # one after: memo.together)
                self._json(routes_post[where], dict(self.asked.body or {}))
            finally:
                memo.wrote()
            return None

    safewrites.install()   # (every write made while a GET is answered is seen from here on)
    memo.serving()   # (pages served from here on: each request asks git itself, nothing kept for the process's life)
    try:
        server = secureheaders.bounded(http.server.ThreadingHTTPServer)(("127.0.0.1", kept["port"] if kept else port), Handler)   # (bounded: no sender holds a connection it sends nothing on, and no more than its most at once)
    except OSError:   # (its old port's taken now: a new address, and a new tab)
        if not kept:
            raise
        kept, token = None, secrets.token_urlsafe(24)
        session = Session(name)
        server = secureheaders.bounded(http.server.ThreadingHTTPServer)(("127.0.0.1", port), Handler)
    port = server.server_port
    if keep:
        keep(kept_now())
    url = session.url(port)   # (its one-time code: never printed, nor on a command line; the browser gets it from opener's file)
    opened = show(session, port, open_browser and not kept)
    print(f"The {title} page: {session.address(port)}  ({note}). " + ("A tab still open reconnects by itself. " if kept else "")
          + f"If no browser opened it: open {opened}")

    if kept and open_browser:
        threading.Thread(target=_reopen_unless_back, args=(ended, lock, tabs, opened), daemon=True).start()

    again, back = os.environ.get(AGAIN, ""), [0.0]

    def watch():   # (closes it once its page is closed (and linger has passed), or after idle's time unused)
        waits = [1.0, gone[0] / 2, gone[1] / 4] + ([idle[0]] if idle else [])
        closed, last = None, time.time()
        while not ended.wait(min(waits)):   # (often enough for the times it keeps to)
            if time.time() - last > min(waits) + (SLEPT if slept is None else slept):   # (the computer slept: no tab could beat, nor anyone use it, meanwhile)
                with lock:
                    used[0] = _woke(tabs)
                closed = None
            last = time.time()
            if again and os.path.exists(again):   # (asked to open its page again: a tab, and the time for it to come)
                with lock:
                    session.fresh()
                    show(session, port, open_browser)
                    back[0], used[0] = time.time(), time.time()
                _asked_again(again, title)
            if session.used and session.folder:   # (the code spent: opener's file goes, here, by no request)
                session.close()
            now = time.time()
            if idle and now - used[0] > idle[0]:
                print(f"No one has used the page for {round(idle[0] / 60)} minutes, so it's closed: {idle[1]} opens it again.")
                break
            with lock:   # (a request under way finishes first, if it holds the lock)
                gone_ = _all_closed(tabs, now, gone) and not (busy and busy()) and now - back[0] >= gone[1]
            if not gone_:
                closed = None
            elif closed is None:
                closed = now
            if gone_ and closed is not None and now - closed >= linger:
                print(f"The {title} page was closed" + (f" {round(linger / 60)} minutes ago." if linger else "."))
                break
        server.shutdown()
    threading.Thread(target=watch, daemon=True).start()
    if ready:
        ready(server, url, token)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        ended.set()
        server.server_close()
        session.close()
