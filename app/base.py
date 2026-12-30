"""What every part needs: the settings file, the log without private links, and the addresses of this PC."""
import ipaddress
import json
import os
import re
import sys
import time
from collections import deque
from pathlib import Path

import aiohttp
import ifaddr

# Others use base.PORT and base.CONFIG, because these can change after they are imported.
PORT = int(os.environ.get("PORT", "8787"))
CONFIG_FILE = Path(os.environ.get("CONFIG") or Path(os.environ.get("APPDATA") or Path.home()) / "stremio-appletv.json")
RECENT = deque(maxlen=200)  # shown in the window and the console
logged = 0  # how many lines there were
# Where a link ends can't be seen, because a broken one may have a space or a quote in it. So the rest of the line goes too.
LINK = re.compile(r"""
    (?:[a-z][a-z0-9+.-]*(?:://|%3A%2F%2F)|magnet:|www\.)[^\n]*
    | (?<![\w.-])(?:(?:[\w-]+\.)+[a-z]{2,}(?::\d+)?[/?]|\d+(?:\.\d+){3}(?::\d+)?/)[^\n]*   # without https://
""", re.I | re.X)
PART = re.compile(r"""[^\s'"<>/]*(?:/|%2F)[^\s'"<>]{16,}""", re.I)  # a piece of one
SECRET = re.compile(r"""
    ((?:[\w-]*(?:token|api[_-]?key|secret|password|signature)|(?<![a-z])(?:key|auth|pass|pwd|sig))["']?\s*(?:=|%3D)\s*
    |(?:[\w-]*(?:token|key|secret|password|signature|auth))["']\s*:\s*)
    (?:"[^"\n]*"?|'[^'\n]*'?|[^\s&]+)
    |((?:authorization["']?\s*:|bearer\s)\s*)[^\n]*
""", re.I | re.X)


def without_links(text):
    """A link can hold a private key, for example of Real-Debrid. The log gets copied and shared, so keep them out."""
    return SECRET.sub(lambda m: f"{m[1] or m[2]}(hidden)", PART.sub("(link)", LINK.sub("(link)", str(text))))


def describe(e):
    """What went wrong, for the log and the window. Of a request, only its kind, its number and the server."""
    if isinstance(e, aiohttp.ClientError):
        asked = getattr(e, "request_info", None)
        host = asked.real_url.host if asked else getattr(e, "host", "")
        return " ".join(str(p) for p in (type(e).__name__, getattr(e, "status", ""), host and f"from {host}") if p)
    text = e.strerror if isinstance(e, OSError) and e.strerror else e  # without the name of the file
    return without_links(text) or type(e).__name__


def is_text(value):
    return isinstance(value, str)


def is_yes_or_no(value):
    return isinstance(value, bool)


def is_number(value):
    """Whether this can be a time or an amount. What comes from outside can also be a word, true, endless or not a number."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) < 1e12


def fits(message, parts):
    """Whether everything that a message has to hold is in it, with values that can be right."""
    return isinstance(message, dict) and all(right(message.get(name)) for name, right in parts.items())


def log(*parts):
    """A line for the window and for whoever helps. Links are left out here, so nobody else has to think of that."""
    global logged
    line = without_links(" ".join(str(p) for p in (time.strftime("%H:%M:%S"), *parts)))
    RECENT.append(line)
    logged += 1
    if sys.stdout:  # the app has no console
        print(line, flush=True)


def resource(name):
    """A file that comes with the program. In the .exe those are unpacked somewhere else."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / name


def load_config():
    """The settings, or empty ones. A damaged file is kept next to it."""
    try:
        config = json.loads(CONFIG_FILE.read_text("utf-8"))
    except FileNotFoundError:
        config = {}
    except (OSError, ValueError):
        config = {}
        try:
            os.replace(CONFIG_FILE, CONFIG_FILE.with_suffix(".damaged"))  # saving would throw the pairing keys away
        except OSError:
            pass
    config.setdefault("tvs", [])  # each: id, name, identifier, address, and credentials once paired
    return config


CONFIG = load_config()


def save_config():
    """Write the settings. Call this after every change of CONFIG."""
    new = CONFIG_FILE.with_suffix(".new")
    new.write_text(json.dumps(CONFIG, indent=2), "utf-8")
    os.replace(new, CONFIG_FILE)  # in one step, so that a crash never leaves half a file


def adapters():
    """The IPv4 networks of this PC, each with the name of its adapter. Leaves out virtual ones when there is a real one."""
    virtual = re.compile(r"vethernet|wsl|virtualbox|vmware|docker|hyper-v|tailscale|zerotier|vpn|wireguard|\btun|\btap", re.I)
    found = []
    for adapter in ifaddr.get_adapters():
        for ip in adapter.ips:
            if ip.is_IPv4 and not ip.ip.startswith(("127.", "169.254.")):
                found.append((adapter.nice_name, ipaddress.ip_interface(f"{ip.ip}/{ip.network_prefix}")))
    return [(name, n) for name, n in found if not virtual.search(name)] or found


def networks():
    """IPv4 networks of this PC."""
    return [n for _, n in adapters()]


def network_kind():
    """How this PC is on the home network: Wi-Fi, cable, or nothing when it isn't."""
    names = [name for name, _ in adapters()]
    if not names:
        return ""
    return "Wi-Fi" if re.search(r"wi-?fi|wireless|wlan|802\.11", names[0], re.I) else "cable"


def own_addresses():
    """Every address that this PC has itself."""
    return {"127.0.0.1", "::1", "localhost"} | {ip.ip for a in ifaddr.get_adapters() for ip in a.ips if ip.is_IPv4}


def address_for(peer):
    """The address of this PC that the given device can reach."""
    if peer == "127.0.0.1":  # a program on this PC
        return peer
    nets = networks()
    try:
        for net in nets:
            if ipaddress.ip_address(peer) in net.network:
                return str(net.ip)
    except ValueError:
        pass
    return str(nets[0].ip) if nets else "127.0.0.1"


def hms(ms):
    """Milliseconds as 0:00:00, the way the cast menu writes a time."""
    s = max(0, int(ms // 1000))
    return f"{s // 3600:02}:{s // 60 % 60:02}:{s % 60:02}"
