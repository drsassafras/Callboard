"""A look at a Tour's remote, for the Integrations page's lights: is it found, can this computer sign in, what system is
it, is the app there, is the folder a push copies to, does its web page answer. Read-only: nothing on the remote changes.

Each step is a light ({"step", "status": ok | warn | fail | off, "text", "detail", "offers", "next"}), in the order
they're asked; one that failed leaves those after it off (nothing to ask a remote that isn't found). An offer is
something the look found that a setting could be ({"setting", "value", "says"}): the apps a TrueNAS lists, the port an
app answers on. A light that isn't green says what to do next ({"title", "steps", "copy", "make_key", "focus"}): the
steps for where the setting-up has got to — this computer's key to copy where the sign-in is refused (or one to make,
where it has none), a command to run once, the setting to look at again — in the formula's own words for its system
([setup]: where SSH is switched on there, where a key goes, where the folder and the port are shown).

What's asked of the remote is the formula's ([discover], callboard/tour.py): the system's own word for itself, and what
lists its apps. Every word sent is held as a push's are (tour.WORD, each setting to its type), over one ssh that never
asks for a password (BatchMode) and keeps no connection.
"""

import difflib
import json
import os
import re
import socket
import subprocess
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

from callboard import tour

LATER = "Checked once the remote is found"
NO_NAME, NO_ANSWER, REFUSED = "this computer can't find that name on its network", "no answer in time", "the connection was refused"
KEYS = ("id_ed25519", "id_ecdsa", "id_rsa")   # (this computer's SSH keys, as ssh looks for them)


def public_key(home: str | None = None) -> str:
    """This computer's public SSH key, as it's pasted into a remote's authorized keys ("" where it has none)."""
    for name in KEYS:
        try:
            with open(os.path.join(home or os.path.expanduser("~"), ".ssh", name + ".pub"), encoding="utf-8") as fh:
                line = fh.readline().strip()
        except (OSError, ValueError):
            continue
        if re.fullmatch(r"(ssh|ecdsa)-[a-z0-9-]+ [A-Za-z0-9+/=]+( [^\x00-\x1f]*)?", line) and len(line) < 4000:
            return line
    return ""


def make_key(home: str | None = None) -> str:
    """A key made for this computer where it has none (ssh-keygen: ed25519, no passphrase, so a push never stops to ask),
    and its public half. One it already has is never touched. ValueError: it couldn't be made."""
    had = public_key(home)
    if had:
        return had
    folder = os.path.join(home or os.path.expanduser("~"), ".ssh")
    path = os.path.join(folder, KEYS[0])
    if os.path.exists(path):
        raise ValueError(f"{path} is there without its .pub: ssh-keygen -y -f {path} > {path}.pub writes it again")
    try:
        os.makedirs(folder, mode=0o700, exist_ok=True)
        got = subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", path], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ValueError(f"ssh-keygen couldn't be run: {e}") from None
    made = public_key(home)
    if got.returncode != 0 or not made:
        raise ValueError(_last(got.stderr) or "ssh-keygen made no key")
    return made
OFFERS = 3   # (how many of what was found are offered as buttons — the nearest to what was typed first: all are named in the line)


def knock(host: str, port: int, timeout: float = 3.0) -> str:
    """Whether something answers at host:port ("" where it does, else why not)."""
    try:
        socket.create_connection((host, port), timeout=timeout).close()
        return ""
    except socket.gaierror:
        return NO_NAME
    except TimeoutError:
        return NO_ANSWER
    except ConnectionRefusedError:
        return REFUSED
    except OSError as e:
        return e.strerror or str(e) or type(e).__name__


def ssh(user: str, host: str, port: int, words: list[str], timeout: float = 15.0) -> tuple[int, str, str]:
    """``words`` run on the remote, as (exit code, what it said, what went wrong)."""
    try:
        got = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", "-o", "ControlMaster=no", "-o", "ControlPath=none",
                              "-p", str(port), "--", f"{user}@{host}", *words], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return got.returncode, got.stdout, got.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "no answer in time"
    except OSError as e:
        return 127, "", str(e)


def values(table: dict, root: str) -> tuple[dict, dict[str, Any], dict[str, str]]:
    """A remote's table as far as it goes — a look helps fill in what's missing, so one a push couldn't use yet is still
    looked at: (its formula, each setting given or defaulted and held to its type, what's wrong with any that isn't)."""
    f = tour.formula(table.get("formula", tour.DEFAULT))
    held: dict[str, Any] = {}
    bad: dict[str, str] = {}
    for k, s in f["settings"].items():
        v = table.get(k, s.get("default"))
        if v is None and "from" in s:
            try:
                v = tour._from_file(root, k, s)
            except (tour.FormulaError, OSError, ValueError):
                v = None
        if v is None or v == "" or v == []:
            continue
        try:
            held[k] = tour._held(k, s["type"], v)
        except tour.FormulaError as e:
            bad[k] = str(e)
    return f, held, bad


def _words(words: list[str], held: dict, where: str) -> list[str] | None:
    """A formula's command with its {setting}s filled in, or None where one isn't given yet or a word isn't safe to send."""
    try:
        out = [tour._fill(w, held, where) for w in words]
    except tour.FormulaError:
        return None
    return out if all(tour.WORD.fullmatch(w) for w in out) else None


def _last(text: str) -> str:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return lines[-1][:200] if lines else ""


def _apps(out: str) -> list[dict] | None:
    """What a formula's app list said (JSON: a list of tables, each with a name), as [{"name", "state", "port"}]."""
    try:
        got = json.loads(out)
    except ValueError:
        return None
    if not isinstance(got, list):
        return None
    apps = []
    for a in got:
        if not isinstance(a, dict) or not isinstance(a.get("name"), str):
            continue
        port = None
        portals = a.get("portals")
        for url in (portals.values() if isinstance(portals, dict) else []):   # (the app's Web UI button: its port)
            try:
                port = port or urlparse(str(url)).port
            except ValueError:
                pass
        apps.append({"name": a["name"], "state": str(a.get("state") or "").lower(), "port": port, "mounts": _mounts(a)})
    return apps


def _mounts(app: dict) -> list[tuple[str, str]]:
    """The folders of the system an app runs with, as (the folder there, where the app sees it), from what the app list
    says of it (TrueNAS: active_workloads' volumes, and each container's): none where it says nothing of them."""
    work = app.get("active_workloads")
    work = work if isinstance(work, dict) else {}
    said = list(work.get("volumes") or []) if isinstance(work.get("volumes"), list) else []
    each = work.get("container_details")
    for c in (each if isinstance(each, list) else []):
        if isinstance(c, dict) and isinstance(c.get("volume_mounts"), list):
            said += c["volume_mounts"]
    out: list[tuple[str, str]] = []
    for v in said:
        if isinstance(v, dict) and isinstance(v.get("source"), str) and v["source"].startswith("/") and str(v.get("type") or "bind") == "bind":
            one = (v["source"].rstrip("/") or "/", str(v.get("destination") or v.get("target") or ""))
            if one not in out:
                out.append(one)
    return out


def _within(a: str, b: str) -> bool:
    """Whether folder ``a`` is ``b`` or inside it."""
    return a == b or a.startswith(b.rstrip("/") + "/")


def look(table: dict, root: str, run: Callable | None = None, answers: Callable | None = None, now: Callable = time.time, key: Callable | None = None) -> dict:
    """The lights of one remote's table ([tour], or one of tour.remotes'), looked at now: {"lights", "at"}."""
    run, answers, key = run or ssh, answers or knock, key or public_key
    lights: list[dict] = []

    def light(step: str, status: str, text: str, detail: str = "", offers: list[dict] | None = None, then: dict | None = None) -> None:
        lights.append({"step": step, "status": status, "text": text, "detail": detail, "offers": offers or [], "next": then})

    def then(title: str, steps: list[str], copy: dict | None = None, make: bool = False, focus: str = "") -> dict:
        return {"title": "Next: " + title, "steps": [s for s in steps if s], "copy": copy, "make_key": make, "focus": focus}

    try:
        f, held, bad = values(table, root)
    except tour.FormulaError as e:
        light("found", "fail", "This remote's type can't be read", str(e))
        return {"lights": lights, "at": int(now())}
    spec = f.get("discover", {})
    system = spec.get("system", {}).get("says") or f["formula"]["title"]

    def setup(k: str) -> str:
        """The formula's own words for that part of setting its system up ({setting}s filled in, where they're given)."""
        said = f.get("setup", {}).get(k, "")
        try:
            return tour._fill(said, held, f"[setup] {k}")
        except tour.FormulaError:
            return said
    has_web = "web_port" in f["settings"]
    later = [("signin", "Sign-in")] + ([("system", spec["system"].get("says", "System"))] if "system" in spec else []) \
        + ([("app", "App")] if "app" in spec else []) + [("dest", "Destination")] + ([("web", "Web page")] if has_web else [])

    def rest(after: str, why: str) -> dict:
        names = [s for s, _ in later]
        for step, title in later[names.index(after) + 1 if after in names else 0:]:
            light(step, "off", title, why)
        return {"lights": lights, "at": int(now())}

    hosts = str(held.get("host", "")).split()
    user, port = str(held.get("user", "")), int(str(held.get("port", 22)))
    if not hosts or not user:
        light("found", "fail" if "host" in bad or "user" in bad else "off", "No host yet" if not hosts else "No SSH user yet", bad.get("host") or bad.get("user") or "Give the remote's host to look for it",
              then=then("say where the remote is", [f"Give Host the address you open {system} at in a browser, without the http://."], focus="host" if not hosts else "user"))
        return rest("", LATER)
    host, why = "", ""
    for h in hosts:
        why = answers(h, port)
        if not why:
            host = h
            break
    if not host:
        if why == NO_NAME:
            what = then("check the address", [f"Check Host against the address you open {system} at in a browser, without the http://.",
                                              "A name some networks don't know (one ending in .local, say) can be given as its IP address instead."], focus="host")
        elif why == REFUSED:
            what = then("switch SSH on there", [f"The machine answers, but nothing is listening on port {port}.", setup("ssh"),
                                                "If SSH is on another port there, give that as SSH Port."], focus="port")
        else:
            what = then("make sure it can be reached", ["Check that the machine is switched on, and on the same network as this computer (or the same VPN).",
                                                        "Check Host against the address you open it at in a browser.", setup("ssh")], focus="host")
        light("found", "fail", "Can't find " + ", ".join(hosts), f"Nothing answers on SSH port {port}: {why}", then=what)
        return rest("", LATER)
    light("found", "ok", f"Found {host}", f"Answers on SSH port {port}")

    def ask(words: list[str], fallback: list[str] | None = None) -> tuple[int, str, str]:
        code, out, err = run(user, host, port, words)
        if code != 0 and fallback:
            code, out, err = run(user, host, port, fallback)
        return code, out, err

    code, _, err = ask(["true"])
    if code != 0:
        said = _last(err) or f"ssh ended with {code}"
        once = f"ssh -p {port} {user}@{host}" if port != 22 else f"ssh {user}@{host}"
        if "Permission denied" in err:
            mine = key()
            what = then(f"give {system} this computer's key",
                        ["Copy this computer's public key." if mine else "This computer has no SSH key yet: make one, then copy it.",
                         # (the account nobody chose: the formula's default, which the system may not have at all)
                         f"SSH User is still the default, {user}. If {system} lists no such account, use the one there that is allowed SSH (an older install has another: the buttons beside this light), and give that one the key." if "user" not in table else "",
                         setup("key"),
                         f"Check that SSH User is the account that key was given to, and that SSH Port is the one {system} shows. Then check again."],
                        copy={"text": mine, "says": "Copy key"} if mine else None, make=not mine, focus="user")
        elif "Host key verification failed" in err or "REMOTE HOST IDENTIFICATION HAS CHANGED" in err:
            changed = "CHANGED" in err
            what = then("confirm it's the right machine",
                        [("The machine at this address isn't the one this computer connected to before. If you reinstalled it, run this in Terminal to forget the old one, then check again."
                          if changed else "This computer has never connected to it. Run this once in Terminal and answer yes, then check again."),
                         "" if changed else "It asks because the first connection is the moment to be sure the address is the machine you mean."],
                        copy={"text": f"ssh-keygen -R {host}" if changed else once, "says": "Copy command"})
        else:
            what = then("check how it signs in", [f"Check SSH User and SSH Port against what {system} shows.", setup("key"), f"To see all that ssh says, run {once} in Terminal."], focus="user")
        # (the accounts this kind of system has come with, each a press away: an older install has an older one)
        others = [{"setting": "user", "value": u, "says": f"Try {u}"} for u in spec.get("signin", {}).get("users", []) if u != user] if "Permission denied" in err else []
        light("signin", "fail", f"Can't sign in as {user}", said, others, then=what)
        return rest("signin", "Checked once this computer can sign in")
    light("signin", "ok", f"Signed in as {user}", "With this computer's SSH key")

    if "system" in spec:
        says = spec["system"].get("says", "System")
        words = _words(spec["system"]["run"], held, "[discover.system] run")
        fb = _words(spec["system"].get("fallback", []), held, "[discover.system] fallback") or None
        if words is None:
            light("system", "off", says, "Checked once its settings are given")
        else:
            code, out, err = ask(words, fb)
            first = _last(out).strip('"')
            on = f.get("tested", {}).get("on", [])
            if code == 0 and first:
                light("system", "ok", first if says.lower() in first.lower() else f"{says} {first}",
                      f"{f['formula']['title']} is supported on {', '.join(on)}" if f["formula"].get("status") == "tested" and on else "")
            else:
                light("system", "warn", f"{says} didn't answer", _last(err) or "It may be another kind of system than this remote's type",
                      then=then("check the remote's type", [f"The sign-in worked, but this machine didn't answer as {says}. If it's another kind of system, change Remote Type.",
                                                            f"If it is {says}: {f['formula']['help']}." if f["formula"].get("help") and "{" not in f["formula"]["help"] else ""], focus="formula"))

    found_port = None
    mounts: list[tuple[str, str]] = []   # (the app's folders on the system, where the app list says them)
    app_name = ""
    if "app" in spec:
        setting = spec["app"]["setting"]
        given = str(held.get(setting, ""))
        words = _words(spec["app"]["run"], held, "[discover.app] run")
        fb = _words(spec["app"].get("fallback", []), held, "[discover.app] fallback") or None
        code, out, err = ask(words, fb) if words else (1, "", "")
        apps = _apps(out) if code == 0 else None
        if apps is None:
            light("app", "fail" if setting in bad else "warn", "The apps here can't be listed", bad.get(setting) or _last(err) or "What the remote said isn't a list of apps")
        else:
            names = [a["name"] for a in apps]
            near = difflib.get_close_matches(given, names, n=OFFERS, cutoff=0.6) if given else names[:OFFERS]
            offers = [{"setting": setting, "value": n, "says": f"Use {n}"} for n in near]
            here = "Apps found here: " + ", ".join(names) if names else "No apps are installed here"
            mine = next((a for a in apps if a["name"] == given), None)
            if mine:
                found_port, mounts, app_name = mine["port"], mine["mounts"], given
                light("app", "ok", f"App {given} found", (mine["state"].capitalize() + ". " if mine["state"] else "") + f"{len(names)} app{'s' if len(names) != 1 else ''} on this system.")
            elif setting in bad:
                light("app", "fail", "The app's name can't be used", bad[setting] + ". " + here, offers)
            else:
                light("app", "warn", f"No app named {given}" if given else "No app chosen yet", here, offers)

    try:
        dest = tour._fill(f["copy"]["dest"], held, "[copy] dest")
    except tour.FormulaError:
        dest = ""
    if not dest or not tour.WORD.fullmatch(dest):
        where = next((k for k in ("dest", "config") if k in f["settings"]), "")
        has = ("The folders " + app_name + " runs with on this system: " + ", ".join(f"{s} (as {d})" if d else s for s, d in mounts)
               + ". Give the one that holds only this project's code. If none does, the app runs from its image alone and a push has nowhere to copy to: it needs a test copy of the app that runs its code from a folder.") if mounts else ""
        light("dest", "fail" if bad else "off", "Destination", next(iter(bad.values()), "Checked once it's given"),
              then=then("say where the code goes", [setup("dest") or f"Give the folder {system} runs this project's code from.", has,
                                                    "A push mirrors into this folder, so never give one that holds the app's settings or your files." if mounts else ""], focus=where))
    else:
        where = next((k for k in ("dest", "config") if k in f["settings"]), "")
        said = f["copy"].get("paths")
        paths = held.get(said[1:-1], []) if isinstance(said, str) else said
        whole = bool(f["copy"].get("whole")) and "." in (paths if isinstance(paths, list) else [])
        code, out, err = ask(["test", "-d", dest])
        # (a push of the whole project mirrors into the folder itself: whatever else is in it is removed. What's there
        # that this project doesn't have is said before any push — a folder of the app's settings, of someone's files)
        there = None
        if code == 0 and whole:
            lcode, lout, _ = ask(["ls", "-A", dest])
            there = [x for x in lout.splitlines() if x] if lcode == 0 else None
        try:
            mine_ = set(os.listdir(root))
        except OSError:
            mine_ = set()
        extra = [x for x in (there or []) if x not in mine_]
        used = [(s, d) for s, d in mounts if _within(dest, s) or _within(s, dest)]
        if code == 0 and extra:
            names = ", ".join(extra[:6]) + (f" and {len(extra) - 6} more" if len(extra) > 6 else "")
            light("dest", "fail", "A push would delete what's in this folder", f"{dest} holds {len(extra)} thing{'s' if len(extra) != 1 else ''} this project doesn't have: {names}",
                  then=then("pick a folder that's only for this code",
                            ["A push copies the whole project here and removes everything else in the folder, so this one would lose what it holds.",
                             "Give a folder that holds nothing but this project's code (an empty one is fine)." + (" " + setup("dest") if setup("dest") else ""),
                             "Or set Paths to Copy to the folders the app needs: then only those are mirrored, each inside this folder." if "paths" in f["settings"] else ""], focus=where))
        elif code == 0 and mounts and not used:
            light("dest", "warn", f"{app_name} doesn't run from this folder", f"{dest} is there, but the app runs with: " + ", ".join(f"{s} (as {d})" if d else s for s, d in mounts),
                  then=then("check it's the app's code folder",
                            [f"Code copied to {dest} would sit there unused: {app_name} doesn't have that folder.",
                             "If the app runs from its image alone, a push has nowhere to copy to: it needs a test copy of the app that runs its code from a folder.",
                             setup("dest")], focus=where))
        elif code == 0:
            light("dest", "ok", "Destination found", dest + (f" · {app_name} has it as {used[0][1]}" if used and used[0][1] else "") + (" · empty" if there == [] else ""))
        else:
            light("dest", "warn", "Destination not found", f"{dest} isn't a folder on the remote",
                  then=then("point it at the right folder", [setup("dest") or f"Give the folder {system} runs this project's code from.",
                                                             "Check the spelling: capital letters count in a path."], focus=next((k for k in ("dest", "config") if k in f["settings"]), "")))

    if has_web:
        web = int(str(held["web_port"])) if re.fullmatch(r"\d+", str(held.get("web_port", ""))) else None
        differs = [{"setting": "web_port", "value": found_port, "says": f"Use {found_port}"}] if found_port and found_port != web else []
        if web is None:
            light("web", "off", "Web page", "Checked once its port is given", differs)
        elif not answers(host, web):
            light("web", "ok", "Web page answers", f"Port {web}")
        else:
            light("web", "warn", f"Nothing answers on port {web}", f"The app's own page opens on port {found_port}" if differs else "It may be stopped, or on another port", differs,
                  then=None if differs else then("find its port", [setup("web"), "If it's stopped, start it there and check again. A push still works without this: it's how the Hub shows what's running."], focus="web_port"))
    return {"lights": lights, "at": int(now())}
