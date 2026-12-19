"""The prepare step's only way to the network (decision 2026-12-18-prepare-step, amended 2026-12-19): a CONNECT proxy the
factory runs itself, outside the sandbox, on 127.0.0.1 at a free port, for as long as step 1 (`uv sync`) runs. Loaded by
path; stdlib only.

Why: on macOS 26 sandbox-exec's "localhost" filter does not match TCP loopback, so no profile that names localhost can
keep a sandboxed `uv` from a local service on port 443. The sandbox now allows outbound TCP only to the proxy's port; the
proxy decides where each tunnel goes:
- only `CONNECT <host>:443`, and only for a host named in the approved uv.lock (lock_hosts: the host of every https URL
  in it; uv.lock is in the prepare set, so the owner approved it). An IP literal is refused unless the lock names it.
- the name is resolved once, here; every address it gives must be public (public(): not loopback, private, link-local,
  unspecified, multicast, reserved or shared, also inside an IPv4-mapped or 6to4 IPv6 address, and not one of this
  machine's own addresses), else refused. The tunnel goes to one of those checked addresses (tried in order): never a second lookup, so a
  lock host that resolves to a private address (DNS rebinding) is refused.
- every CONNECT, let through or refused, is a line in the prepare log (lines()).
"""

import ipaddress
import re
import select
import socket
import socketserver
import subprocess
import threading
import tomllib
from urllib.parse import urlsplit

PORT = 443
HEAD_MAX = 8192  # bytes of request head read before refusing
IDLE = 300  # seconds a tunnel may sit with no data before it is closed


def lock_hosts(lock_text):
    """The host names (lower case) of every https URL in a uv.lock text; an unreadable lock names none."""
    try:
        data = tomllib.loads(lock_text)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError):
        return set()
    out = set()

    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str) and re.match(r"(?:git\+)?https://", x):
            try:
                host = urlsplit(x.removeprefix("git+")).hostname
            except ValueError:
                return
            if host:
                out.add(host.rstrip(".").lower())

    walk(data.get("package") or [])
    return out


def own_addresses():
    """This machine's own addresses: every inet/inet6 address ifconfig lists (interfaces only). The host name is never
    looked up: its addresses are interface addresses already, and the lookup can stall ~30 s on a macOS runner (mDNS)."""
    out = set()
    try:
        text = subprocess.run(["/sbin/ifconfig"], capture_output=True, text=True, timeout=10, check=False).stdout
        out |= {a.split("%")[0] for a in re.findall(r"\binet6? ([0-9a-fA-F:.%a-z0-9]+)", text)}
    except (OSError, subprocess.TimeoutExpired):
        pass
    return {str(ipaddress.ip_address(a)) for a in out if _ip(a)}


def _ip(text):
    try:
        return ipaddress.ip_address(text.split("%")[0])
    except ValueError:
        return None


def public(addr, own=frozenset()):
    """True only for a public unicast address that is not this machine's (own: its addresses, as text)."""
    ip = _ip(addr)
    if ip is None:
        return False
    inner = [ip]
    if ip.version == 6:
        inner += [x for x in (ip.ipv4_mapped, ip.sixtofour, *(ip.teredo or ())) if x is not None]
    for x in inner:
        if not x.is_global or x.is_multicast or x.is_unspecified or x.is_loopback or x.is_link_local or x.is_private:
            return False
        if x.is_reserved or str(x) in own:
            return False
    return True


def resolve(host):
    """Every address `host` resolves to for TCP port 443."""
    return [a[4][0] for a in socket.getaddrinfo(host, PORT, type=socket.SOCK_STREAM)]


def dial(addr):
    return socket.create_connection((addr, PORT), timeout=30)


class Proxy:
    """with Proxy(hosts) as p: ... p.port ...; p.lines() after. resolve/dial/own: for tests."""

    def __init__(self, hosts, *, resolve=resolve, dial=dial, own=None):
        self.hosts = {h.rstrip(".").lower() for h in hosts}
        self.resolve, self.dial = resolve, dial
        self.own = own_addresses() if own is None else set(own)
        self._lines, self._lock = [], threading.Lock()
        proxy = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                proxy.serve(self.request)

        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler, bind_and_activate=True)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()

    def log(self, line):
        with self._lock:
            self._lines.append(line)

    def lines(self):
        with self._lock:
            return list(self._lines)

    def check(self, target):
        """(the checked addresses to try, in order, '') or ([], why refused) for a CONNECT target 'host:port'."""
        m = re.fullmatch(r"\[?([^\[\]\s]+?)\]?:(\d{1,5})", target)
        if not m:
            return [], "not host:port"
        host, port = m.group(1).rstrip(".").lower(), int(m.group(2))
        if port != PORT:
            return [], f"port {port} (only {PORT})"
        if host not in self.hosts:
            return [], "not a host named in uv.lock"
        try:
            addrs = self.resolve(host)
        except OSError as e:
            return [], f"cannot resolve ({e})"
        if not addrs:
            return [], "resolves to nothing"
        if bad := [a for a in addrs if not public(a, self.own)]:
            return [], f"resolves to a non-public address ({', '.join(bad[:3])})"
        return list(dict.fromkeys(addrs)), ""

    def serve(self, client):
        client.settimeout(30)
        head = b""
        try:
            while b"\r\n\r\n" not in head and len(head) < HEAD_MAX:
                chunk = client.recv(4096)
                if not chunk:
                    return
                head += chunk
            first = head.split(b"\r\n", 1)[0].decode("latin-1")
            parts = first.split()
            if len(parts) != 3 or parts[0] != "CONNECT" or b"\r\n\r\n" not in head:
                self.log(f"refused {first[:120]!r}: not a CONNECT request")
                client.sendall(b"HTTP/1.1 405 Method Not Allowed\r\nConnection: close\r\n\r\n")
                return
            addrs, why = self.check(parts[1])
            if why:
                self.log(f"refused CONNECT {parts[1][:120]}: {why}")
                client.sendall(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n")
                return
            upstream, addr, errs = None, "", []
            for addr in addrs:  # each one already checked: no second lookup
                try:
                    upstream = self.dial(addr)
                    break
                except OSError as e:
                    errs.append(f"{addr}: {e}")
            if upstream is None:
                self.log(f"failed CONNECT {parts[1]}: {'; '.join(errs)[:300]}")
                client.sendall(b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n")
                return
            self.log(f"CONNECT {parts[1]} -> {addr}")
            with upstream:
                client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                rest = head.split(b"\r\n\r\n", 1)[1]
                if rest:
                    upstream.sendall(rest)
                _pump(client, upstream)
        except OSError:
            return
        finally:
            client.close()


def _pump(a, b):
    """Copy bytes both ways until either side closes or IDLE seconds pass with nothing."""
    a.settimeout(None)
    b.settimeout(None)
    peer = {a: b, b: a}
    while True:
        ready, _, _ = select.select([a, b], [], [], IDLE)
        if not ready:
            return
        for s in ready:
            data = s.recv(65536)
            if not data:
                return
            peer[s].sendall(data)
