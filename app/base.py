"""What every part needs: the settings file, the log without private links, and the addresses of this PC."""
import ipaddress
import json
import os
import re
import sys
import time
from collections import deque
from pathlib import Path

import ifaddr

# Others use base.PORT and base.CONFIG, because these can change after they are imported.
PORT = int(os.environ.get("PORT", "8787"))
CONFIG_FILE = Path(os.environ.get("CONFIG") or Path(os.environ.get("APPDATA") or Path.home()) / "stremio-appletv.json")
RECENT = deque(maxlen=200)  # shown in the window
LINK = re.compile(r"""(?:[a-z][a-z0-9+.-]*://|magnet:|www\.)[^\s'"<>]+|[^\s'"<>/]*(?:/|%2F)[^\s'"<>]{16,}""", re.I)


def without_links(text):
    """A link can hold a private key, for example of Real-Debrid. The log gets copied and shared, so keep them out."""
    return LINK.sub("(link)", str(text))


def log(*parts):
    """A line for the window and for whoever helps. Links are left out here, so nobody else has to think of that."""
    line = without_links(" ".join(str(p) for p in (time.strftime("%H:%M:%S"), *parts)))
    RECENT.append(line)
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


def networks():
    """IPv4 networks of this PC, leaving out virtual adapters when there is a real one."""
    virtual = re.compile(r"vethernet|wsl|virtualbox|vmware|docker|hyper-v|tailscale|zerotier|vpn|wireguard|\btun|\btap", re.I)
    found = []
    for adapter in ifaddr.get_adapters():
        for ip in adapter.ips:
            if ip.is_IPv4 and not ip.ip.startswith(("127.", "169.254.")):
                found.append((bool(virtual.search(adapter.nice_name)), ipaddress.ip_interface(f"{ip.ip}/{ip.network_prefix}")))
    real = [n for is_virtual, n in found if not is_virtual]
    return real or [n for _, n in found]


def own_addresses():
    """Every address that this PC has itself."""
    return {"127.0.0.1", "::1", "localhost"} | {ip.ip for a in ifaddr.get_adapters() for ip in a.ips if ip.is_IPv4}


def address_for(peer):
    """The address of this PC that the given device can reach."""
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
