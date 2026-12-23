#!/usr/bin/env bash
# lib/prepare.py and lib/egress.py, the install of a repository's locked packages: its time limit, and the one way out to the network.
set -u
cd "$(dirname "$0")/.."
[ "$(uname)" = Darwin ] || { echo "SKIP: it needs macOS (sandbox-exec, lsof)"; exit 0; }
. tests/tmpdir.sh  # a test folder outside the tool scratch folder and the per-user temp folder
ROOT="$(pwd -P)"
H="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$H" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${H:?}"' EXIT
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }

# a stand-in for uv that never ends; it runs inside the box
mkdir -p "$H/uvbin"; printf '#!/bin/sh\n[ "$1 $2" = "python dir" ] && exit 1\nsleep 30\n' > "$H/uvbin/uv"; chmod +x "$H/uvbin/uv"; export PATH="$H/uvbin:$PATH"
A="$H/areas/test"; S="$A/.factory"; mkdir -p "$S/work" "$S/shell" "$S/cache/uv"; echo '[project]' > "$A/pyproject.toml"

python3 -I - "$ROOT" "$S" "$H" <<'PY'
import importlib.util, shutil, socket, sys, tempfile, threading
from pathlib import Path
root, site, h = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
def load(n, p):
    s = importlib.util.spec_from_file_location(n, root + "/" + p); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
sb, pr = load("sandbox", "lib/sandbox.py"), load("prepare", "lib/prepare.py")
clone = Path(tempfile.mkdtemp(dir=site / "work")).resolve(); tmp = Path(tempfile.mkdtemp()).resolve()
st = Path(tempfile.mkdtemp(prefix="factory-prepare-", dir=pr.staging_root())).resolve()
try:
    why = pr.install(("uv", "sync", "--frozen"), clone, st, sandbox=sb, shell=site / "shell", cache=pr.cache_dir(site), tmp=tmp / "t",
                     log=tmp / "p.log", hidden=[Path.home(), h, site.parent], timeout=2)
    assert why == "timed out after 2 seconds", why
    assert "(exit timeout)" in (tmp / "p.log").read_text()
    (clone / ".venv").symlink_to(tmp)
    why = pr.install(("uv", "sync", "--frozen"), clone, st, sandbox=sb, shell=site, cache=tmp, tmp=tmp, log=tmp / "q.log", hidden=[], timeout=2)
    assert why.startswith("not run:") and ".venv already exists" in why, why
    (clone / ".venv").unlink()
    assert str(site.parent / "pyproject.toml") in pr.project_files_above(site / "work" / "x"), pr.project_files_above(site / "work" / "x")
finally:
    shutil.rmtree(clone); shutil.rmtree(tmp); shutil.rmtree(st)
# the network: closed by default. network=<port> opens only outbound TCP to that port, where the factory's own CONNECT
# proxy listens (lib/egress.py). On macOS 26 sandbox-exec's "localhost" never matches TCP loopback (CI let 127.0.0.1:443
# through every localhost deny), so nothing here relies on it: strict everywhere, no skip.
eg = load("egress", "lib/egress.py")
hid = Path(tempfile.mkdtemp(prefix="f31-", dir="/private/tmp")).resolve(); w = Path(tempfile.mkdtemp()).resolve()  # short: a socket path
us = socket.socket(socket.AF_UNIX); us.bind(str(hid / "a.sock")); us.listen(5)
ts = socket.socket(); ts.bind(("0.0.0.0", 0)); ts.listen(5); port = ts.getsockname()[1]
def serve(x):
    while True:
        x.accept()[0].close()
for x in (us, ts):
    threading.Thread(target=serve, args=(x,), daemon=True).start()
own = sorted(a for a in eg.own_addresses() if ":" not in a and not a.startswith("127."))[:1]
py = shutil.which("python3")
def boxed(code, net):
    return sb.run([py, "-I", "-c", code], write=[w], read=[], hidden=[hid], cwd=w, env={}, timeout=60, network=net)[1].decode()
probe = f"""
import socket
for fam, addr in ((socket.AF_UNIX, {str(hid / 'a.sock')!r}), (socket.AF_INET, ('127.0.0.1', {port})), *((socket.AF_INET, (a, {port})) for a in {own!r})):
    try:
        c = socket.socket(fam); c.settimeout(3); c.connect(addr); print('CONNECTED', addr)
    except OSError as e:
        print('refused', addr, e.errno)
"""
l443 = socket.socket(); l443.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
import errno, time
for left in range(240, -1, -1):  # another copy of this test may hold the port: wait up to 2 minutes for it
    try:
        l443.bind(("0.0.0.0", 443)); l443.listen(5); break  # macOS lets a user listen on 443 (0.0.0.0): strict, no skip
    except OSError as e:
        if e.errno != errno.EADDRINUSE or not left: raise
        time.sleep(0.5)
threading.Thread(target=serve, args=(l443,), daemon=True).start()
listed = {"127.0.0.1", "localhost", "::1", *own, "pypi.org"}  # even when uv.lock names them, the addresses decide
with eg.Proxy(listed) as px:
    for net in (False, px.port):  # a unix socket, loopback and this machine's own address on another port: closed
        out = boxed(probe, net)
        assert "CONNECTED" not in out and out.count("refused") == 2 + len(own), (net, out)
    hosts = ["127.0.0.1", "localhost", "::1", *own]
    direct = f"import socket\nfor h in {hosts!r}:\n try:\n  socket.create_connection((h, 443), timeout=3); print('CONNECTED', h)\n except OSError:\n  print('refused', h)"
    out = boxed(direct, px.port)
    assert "CONNECTED" not in out and out.count("refused") == len(hosts), ("443 on this machine, directly", out)
    via = f"""import socket
for t in {[*(f"[{h}]:443" if ":" in h else f"{h}:443" for h in hosts), "example.org:443", "pypi.org:80", "pypi.org:443"]!r}:
    c = socket.create_connection(('127.0.0.1', {px.port}), timeout=10); c.sendall(f'CONNECT {{t}} HTTP/1.1\\r\\nHost: {{t}}\\r\\n\\r\\n'.encode())
    print(t, c.recv(100).split(b'\\r\\n')[0].decode()); c.close()
"""
    out = boxed(via, px.port)
    for h in hosts:
        assert f"{h}:443 HTTP/1.1 403" in out.replace("[", "").replace("]", ""), ("443 on this machine, through the proxy", h, out)
    assert "example.org:443 HTTP/1.1 403" in out and "pypi.org:80 HTTP/1.1 403" in out, ("unlisted host, other port", out)
    assert "pypi.org:443 HTTP/1.1 200" in out, ("pypi.org (in uv.lock, public) connects", out)
    lines = px.lines()
assert any(x.startswith("CONNECT pypi.org:443 -> ") for x in lines) and any("not a host named in uv.lock" in x for x in lines), lines
assert any("non-public address" in x for x in lines) and any("port 80" in x for x in lines), lines
prof = sb.profile([], [], [], network=4242)
assert '(allow network-outbound (remote tcp "*:4242"))' in prof and "443" not in prof and "mDNSResponder" not in prof and "(deny network*)" in prof
assert "network-outbound" not in sb.profile([], [], []) and "(deny mach-lookup)" in prof and "(deny file-write*)" in prof
for bad in (443, True, "tls", 70000):
    try:
        sb.profile([], [], [], network=bad); raise AssertionError(bad)
    except ValueError:
        pass
# starting the proxy never looks up the host name (that stalled ~30 s on a macOS runner: mDNS); own addresses come from the interfaces
import time
_gai = socket.getaddrinfo
def _no_lookup(*a, **k): raise AssertionError(("a name lookup while starting the proxy", a))
socket.getaddrinfo = _no_lookup
try:
    t0 = time.time(); px = eg.Proxy({"x.example"}); took = time.time() - t0
    mine = eg.own_addresses()
finally:
    socket.getaddrinfo = _gai
    px.server.server_close()
assert took < 2, f"Proxy() took {took:.1f}s"
assert "127.0.0.1" in mine and mine == px.own, mine
t0 = time.time()
with eg.Proxy({"x.example"}): pass
assert time.time() - t0 < 2, "starting and stopping the proxy takes under 2 s"
# the address check, with a stub resolver: runs on the exact addresses the tunnel would use (no second lookup)
names = {"loop": ["127.0.0.1"], "ten": ["10.1.2.3"], "r172": ["172.16.5.4"], "r192": ["192.168.1.1"], "ll": ["169.254.9.9"],
         "ll6": ["fe80::1"], "ula": ["fd00::1"], "v6loop": ["::1"], "mapped": ["::ffff:127.0.0.1"], "mapped10": ["::ffff:10.0.0.1"],
         "sixtofour": ["2002:7f00:1::1"], "unspec": ["0.0.0.0"], "mcast": ["224.0.0.251"], "cgnat": ["100.64.0.1"],
         "rebind": ["93.184.216.34", "10.0.0.1"], "self": ["1.1.1.1"], "good": ["93.184.216.34", "2606:2800:21f:cb07:6820:80da:af6b:8b2c"]}
p = eg.Proxy({f"{n}.example" for n in names} | {"Upper.Example."}, resolve=lambda h: names.get(h.split(".")[0], ["93.184.216.34"]), own={"1.1.1.1"})
try:
    for n in names:
        addrs, why = p.check(f"{n}.example:443")
        if n == "good":
            assert addrs == names["good"] and why == "", (n, addrs, why)
        else:
            assert addrs == [] and "non-public" in why, (n, addrs, why)
    assert p.check("upper.example:443")[1] == "" and p.check("UPPER.example.:443")[1] == "", "names: any case, trailing dot"
    assert "not a host named" in p.check("other.example:443")[1] and "not a host named" in p.check("127.0.0.1:443")[1]
    assert "port 80" in p.check("good.example:80")[1] and "not host:port" in p.check("good.example")[1]
finally:
    p.server.server_close()
# the tunnel itself, with a stub dial to a local echo server: 200, then bytes both ways; the log names the address
echo = socket.socket(); echo.bind(("127.0.0.1", 0)); echo.listen(5)
def echo_once():
    c = echo.accept()[0]; c.sendall(c.recv(100)); c.close()
threading.Thread(target=echo_once, daemon=True).start()
with eg.Proxy({"good.example"}, resolve=lambda h: ["93.184.216.34"], dial=lambda a: socket.create_connection(echo.getsockname()), own=set()) as p:
    c = socket.create_connection(("127.0.0.1", p.port), timeout=10); c.sendall(b"CONNECT good.example:443 HTTP/1.1\r\n\r\nhello")
    got = b""
    while b"hello" not in got:
        got += c.recv(100)
    c.close()
    assert got.startswith(b"HTTP/1.1 200") and p.lines() == ["CONNECT good.example:443 -> 93.184.216.34"], (got, p.lines())
lock = '''version = 1
[[package]]
name = "a"
source = { registry = "https://pypi.org/simple" }
sdist = { url = "https://files.pythonhosted.org/a.tar.gz", hash = "sha256:00" }
wheels = [{ url = "https://Files.Example.ORG./a.whl", hash = "sha256:00" }]
[[package]]
name = "b"
source = { git = "git+https://github.com/o/b?rev=1#abc" }
[[package]]
name = "c"
source = { url = "http://plain.example/c.whl" }
'''
assert eg.lock_hosts(lock) == {"pypi.org", "files.pythonhosted.org", "files.example.org", "github.com"}, eg.lock_hosts(lock)
assert eg.lock_hosts("not toml [") == set()
shutil.rmtree(w); shutil.rmtree(hid)
PY
ok "time limit: stopped and logged; an existing .venv (a link) refuses; network: only the factory's proxy port; unix sockets, loopback and this machine's own address refused directly; through the proxy only CONNECT to port 443 of a uv.lock host at a public address (loopback, private, link-local, ULA, IPv4-mapped, 6to4, multicast, CGNAT, rebinding and own addresses refused), pypi.org connects; lock hosts read from every https URL" $?
exit $fail
