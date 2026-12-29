"""Stremio's cast menu, the backup for when Stremio itself can't be followed."""
import asyncio
import re
import socket
import struct
import time
import uuid
from html import escape, unescape

import aiohttp
import psutil
from aiohttp import web

import base
import stremio
from base import address_for, describe, hms, log, own_addresses
from follow import Follower

SERVICE = "urn:schemas-upnp-org:service:"
DEVICE = "urn:schemas-upnp-org:device:MediaRenderer:1"
SINK = ",".join(f"http-get:*:{t}:*" for t in ("video/mp4", "video/x-mkv", "video/x-matroska", "video/webm", "video/mpeg", "video/avi", "*"))
ACTIONS = {
    "AVTransport": {
        "SetAVTransportURI": ("InstanceID CurrentURI CurrentURIMetaData", ""),
        "Play": ("InstanceID Speed", ""), "Pause": ("InstanceID", ""), "Stop": ("InstanceID", ""),
        "Seek": ("InstanceID Unit Target", ""),
        "GetTransportInfo": ("InstanceID", "CurrentTransportState CurrentTransportStatus CurrentSpeed"),
        "GetPositionInfo": ("InstanceID", "Track TrackDuration TrackMetaData TrackURI RelTime AbsTime RelCount AbsCount"),
        "GetMediaInfo": ("InstanceID", "NrTracks MediaDuration CurrentURI CurrentURIMetaData NextURI NextURIMetaData PlayMedium RecordMedium WriteStatus"),
    },
    "RenderingControl": {
        "GetVolume": ("InstanceID Channel", "CurrentVolume"), "SetVolume": ("InstanceID Channel DesiredVolume", ""),
        "GetMute": ("InstanceID Channel", "CurrentMute"), "SetMute": ("InstanceID Channel DesiredMute", ""),
    },
    "ConnectionManager": {
        "GetProtocolInfo": ("", "Source Sink"),
        "GetCurrentConnectionIDs": ("", "ConnectionIDs"),
        "GetCurrentConnectionInfo": ("ConnectionID", "RcsID AVTransportID ProtocolInfo PeerConnectionManager PeerConnectionID Direction Status"),
    },
}
XML = '<?xml version="1.0" encoding="utf-8"?>'


def transport(player):
    """The state in the words of the cast menu. A video from somewhere else doesn't count."""
    if player.is_active() or player.is_preparing:
        return {"loading": "TRANSITIONING", "playing": "PLAYING", "paused": "PAUSED_PLAYBACK"}[player.state()]
    return "STOPPED" if player.uri else "NO_MEDIA_PRESENT"


async def act(controls, player, action, a):
    """Do one action of the cast menu. Returns its answers in the order of ACTIONS."""
    vlc = player.vlc
    if action == "SetAVTransportURI":
        player.load(a["CurrentURI"], a["CurrentURIMetaData"])
    elif action == "Play":
        if Follower.current and Follower.current.on:
            raise RuntimeError("Already playing on the TV, no need to cast")
        await player.cast()
    elif action == "Pause":
        await controls.do("pause", player=player, who="Stremio")
    elif action == "Stop":
        player.stop()
    elif action == "Seek":
        m = re.fullmatch(r"(\d+):(\d+):(\d+)(?:\.\d+)?", a["Target"])
        if not m:
            raise RuntimeError("Only seeking by time is supported")
        await controls.do("seek", player.base + player.offset + ((int(m[1]) * 60 + int(m[2])) * 60 + int(m[3])) * 1000, player=player)
    elif action == "GetTransportInfo":
        return transport(player), "OK", 1
    elif action == "GetPositionInfo":
        t = hms(player.position())
        return int(bool(player.uri)), hms(vlc.duration), player.meta, player.uri, t, t, 0, 0
    elif action == "GetMediaInfo":
        return int(bool(player.uri)), hms(vlc.duration), player.uri, player.meta, "", "", "NETWORK", "NOT_IMPLEMENTED", "NOT_IMPLEMENTED"
    elif action == "GetVolume":
        return (100,)  # VLC on Apple TV has no volume control
    elif action == "GetMute":
        return (0,)
    elif action == "GetProtocolInfo":
        return "", SINK
    elif action == "GetCurrentConnectionIDs":
        return (0,)
    elif action == "GetCurrentConnectionInfo":
        return 0, 0, "", "", -1, "Input", "OK"
    return ()


def device_xml(player):
    """What this Apple TV says about itself."""
    base = f"/dlna/{player.tv['id']}"
    services = "".join(
        f"<service><serviceType>{SERVICE}{s}:1</serviceType><serviceId>urn:upnp-org:serviceId:{s}</serviceId><SCPDURL>{base}/{s}.xml</SCPDURL>"
        f"<controlURL>{base}/{s}/control</controlURL><eventSubURL>{base}/{s}/event</eventSubURL></service>" for s in ACTIONS)
    return (f'{XML}<root xmlns="urn:schemas-upnp-org:device-1-0"><specVersion><major>1</major><minor>0</minor></specVersion><device>'
            f"<deviceType>{DEVICE}</deviceType><friendlyName>{escape(player.name)}</friendlyName><manufacturer>Stremio to Apple TV helper</manufacturer>"
            f"<modelName>VLC on Apple TV</modelName><UDN>{player.udn}</UDN><serviceList>{services}</serviceList></device></root>")


def scpd_xml(service):
    """Which actions a service has."""
    names, actions = set(), ""
    for action, (ins, outs) in ACTIONS[service].items():
        args = ""
        for direction, words in (("in", ins), ("out", outs)):
            for n in words.split():
                names.add(n)
                args += f"<argument><name>{n}</name><direction>{direction}</direction><relatedStateVariable>A_ARG_TYPE_{n}</relatedStateVariable></argument>"
        actions += f"<action><name>{action}</name><argumentList>{args}</argumentList></action>"
    table = "".join(f'<stateVariable sendEvents="no"><name>A_ARG_TYPE_{n}</name><dataType>string</dataType></stateVariable>' for n in sorted(names))
    return (f'{XML}<scpd xmlns="urn:schemas-upnp-org:service-1-0"><specVersion><major>1</major><minor>0</minor></specVersion><actionList>{actions}</actionList>'
            f'<serviceStateTable>{table}<stateVariable sendEvents="yes"><name>LastChange</name><dataType>string</dataType></stateVariable></serviceStateTable></scpd>')


def xml(text, status=200):
    return web.Response(body=text.encode("utf-8"), status=status, headers={"Content-Type": 'text/xml; charset="utf-8"', "Ext": ""})


def routes(manager):
    """What Stremio asks a TV in its cast menu."""
    def player_of(request):
        player = manager.player(request.match_info["tv"])
        if player is None:
            raise web.HTTPNotFound()
        return player

    async def describe(request):
        player, name = player_of(request), request.match_info["name"]
        if name == "device":
            return xml(device_xml(player))
        if name not in ACTIONS:
            raise web.HTTPNotFound()
        return xml(scpd_xml(name))

    async def control(request):
        player = player_of(request)
        service = request.match_info["name"]
        action = re.search(r'#(\w+)"?\s*$', request.headers.get("SOAPAction", ""))
        spec = action and ACTIONS.get(service, {}).get(action[1])
        envelope = lambda inner: (f'{XML}<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
                                  f"<s:Body>{inner}</s:Body></s:Envelope>")
        fault = lambda code, text: xml(envelope(
            f'<s:Fault><faultcode>s:Client</faultcode><faultstring>UPnPError</faultstring><detail><UPnPError xmlns="urn:schemas-upnp-org:control-1-0">'
            f"<errorCode>{code}</errorCode><errorDescription>{escape(text)}</errorDescription></UPnPError></detail></s:Fault>"), 500)
        if not spec:
            return fault(401, "Invalid Action")
        text, args = await request.text(), {}
        for n in spec[0].split():
            m = re.search(rf"<{n}(?:\s[^>]*)?>(.*?)</{n}>", text, re.S)
            args[n] = unescape(m[1]) if m else ""
        try:
            values = await act(manager.controls, player, action[1], args)
        except Exception as e:
            log(f"{action[1]}:", describe(e))
            return fault(501, str(e))
        out = "".join(f"<{n}>{escape(str(v))}</{n}>" for n, v in zip(spec[1].split(), values))
        return xml(envelope(f'<u:{action[1]}Response xmlns:u="{SERVICE}{service}:1">{out}</u:{action[1]}Response>'))

    async def event(request):
        # Events are optional: Stremio also asks for the state itself.
        return web.Response(headers={"SID": request.headers.get("SID") or f"uuid:{uuid.uuid4()}", "TIMEOUT": "Second-1800"})

    return [web.get("/dlna/{tv}/{name}.xml", describe), web.post("/dlna/{tv}/{name}/control", control), web.route("*", "/dlna/{tv}/{name}/event", event)]


class Ssdp(asyncio.DatagramProtocol):
    """Answers Stremio's search for TVs. Only answers this PC, so other people's Stremio won't list it."""

    def __init__(self, players):
        self.players = players

    @property
    def answers(self):
        if Follower.current and Follower.current.on:
            return  # Stremio already plays on the TV by itself
        for p in self.players:
            place = f"/dlna/{p.tv['id']}/device.xml"
            yield p.udn, p.udn, place
            for t in ["upnp:rootdevice", DEVICE] + [f"{SERVICE}{s}:1" for s in ACTIONS]:
                yield t, f"{p.udn}::{t}", place

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        text = data.decode("utf-8", "replace")
        if not text.startswith("M-SEARCH") or addr[0] not in own_addresses():
            return
        m = re.search(r"^ST:\s*(.+?)\s*$", text, re.I | re.M)
        for t, usn, place in self.answers:
            if m and m[1] in ("ssdp:all", t):
                self.answer(t, usn, place, addr[0], addr)

    def answer(self, t, usn, place, ip, addr):
        self.transport.sendto((
            f"HTTP/1.1 200 OK\r\nCACHE-CONTROL: max-age=1800\r\nEXT:\r\nLOCATION: http://{ip}:{base.PORT}{place}\r\n"
            f"SERVER: Windows/10 UPnP/1.0 StremioAppleTV/1.0\r\nST: {t}\r\nUSN: {usn}\r\n\r\n").encode(), addr)

    def tell_stremio(self):
        """Send the answers straight to Stremio on this PC, for when its search doesn't reach this program."""
        for process in psutil.process_iter(["name"]):
            try:
                if not (process.info["name"] or "").lower().startswith("stremio"):
                    continue
                connections = process.net_connections(kind="udp4")
            except (psutil.Error, OSError):
                continue
            for c in connections:
                if c.laddr and c.laddr.ip in own_addresses() | {"0.0.0.0"} and c.laddr.port not in (1900, 5353):
                    ip = address_for("0.0.0.0") if c.laddr.ip == "0.0.0.0" else c.laddr.ip
                    for t, usn, place in list(self.answers):
                        if t == DEVICE:
                            self.answer(t, usn, place, ip, (ip, c.laddr.port))


async def start_ssdp(players):
    """Listen for searches for TVs, on every network of this PC."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if hasattr(socket, "SO_REUSEPORT"):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    sock.bind(("", 1900))
    sock.setblocking(False)
    joined = set()

    async def join():
        # Repeats, because the network can change when a laptop wakes up or switches Wi-Fi.
        while True:
            for ip in own_addresses() - {"::1", "localhost"} - joined:
                try:
                    sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, struct.pack("4s4s", socket.inet_aton("239.255.255.250"), socket.inet_aton(ip)))
                    joined.add(ip)
                except OSError:
                    pass
            await asyncio.sleep(15)

    _, ssdp = await asyncio.get_running_loop().create_datagram_endpoint(lambda: Ssdp(players), sock=sock)
    return ssdp, asyncio.create_task(join())


async def watch_stremio(manager, ssdp):
    """Check whether Stremio lists the Apple TVs, help it along if not, and say so in the window."""
    session, players = manager.session, manager.players
    said, missing_since = None, None
    while True:
        if manager.follower.on:
            await asyncio.sleep(3)
            continue
        try:
            async with session.get(f"{stremio.SERVER}/casting/", timeout=aiohttp.ClientTimeout(total=3)) as r:
                listed = {d.get("id") for d in await r.json(content_type=None)}
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError, AttributeError, TypeError):
            listed = None
        if listed is None:
            missing_since, now = None, "waiting for Stremio to start"
            manager.stremio = "off"
        elif not players:
            missing_since, now = None, None
            manager.stremio = "no-tvs"
        elif all(p.tv["id"] in listed for p in players):
            missing_since, now = None, "it lists " + ", ".join(p.name for p in players) + " in the cast menu"
            manager.stremio = "ok"
        else:
            missing_since = missing_since or time.monotonic()
            await asyncio.to_thread(ssdp.tell_stremio)
            manager.stremio = "looking" if time.monotonic() - missing_since < 20 else "missing"
            now = said if time.monotonic() - missing_since < 20 else "it does NOT see the Apple TVs. Restart Stremio, and turn off any VPN"
        if now and now != said:
            log("Stremio:", now)
            said = now
        await asyncio.sleep(3 if missing_since or not players else 6)
