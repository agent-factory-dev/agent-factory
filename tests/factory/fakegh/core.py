"""A fake GitHub server for the real Core: it is the `transport`, so the real request code runs against it.

It checks bearer tokens (the machine token, or installation tokens it minted after verifying a JWT's RS256 signature with
`openssl`), can be told to fail the next calls (5xx, secondary limit), and dispatches REST routes that the area fakes
(issues.py, pulls.py) register. `make_core()` wires a Core to a server with a fake clock, so tests never sleep.
"""

import base64
import json
import re
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from github.core import Core

API = "https://api.fake.test"
MACHINE_BEARER = "fake-machine-user-token-0001"
KEYCHAIN_TOKEN, KEYCHAIN_KEY = "factory-machine-token", "factory-app-key"
APP_ID, INSTALLATION_ID = "424242", "99"
MACHINE_USER = {"login": "factory-user", "id": 7001, "type": "User"}
APP_SLUG = "lab-factory"
APP_BOT = {"login": f"{APP_SLUG}[bot]", "id": 7002, "type": "Bot"}

CFG = {
    "identity": "machine-user",
    "api_url": API,
    "api_version": "2022-11-28",
    "user_agent": "agent-factory-test",
    "app_id": APP_ID,
    "installation_id": INSTALLATION_ID,
    "keychain_app_key": KEYCHAIN_KEY,
    "keychain_token": KEYCHAIN_TOKEN,
    "jwt_ttl_s": 540,
    "token_refresh_margin_s": 300,
    "retries": 3,
    "retry_base_s": 2,
    "min_mutation_spacing_s": 1.5,
}


def b64url_decode(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def make_key():
    """A throwaway RSA key pair, made with openssl. Returns (private PEM, public PEM)."""
    priv = subprocess.run(["openssl", "genrsa", "2048"], check=True, capture_output=True, text=True).stdout
    pub = subprocess.run(["openssl", "rsa", "-pubout"], input=priv, check=True, capture_output=True, text=True).stdout
    return priv, pub


class Clock:
    """Fake time: `sleep` moves it, so spacing and retry waits are visible and cost nothing."""

    def __init__(self, start=1_800_000_000.0):
        self.now, self.sleeps = start, []

    def time(self):
        return self.now

    def sleep(self, s):
        self.sleeps.append(s)
        self.now += s


class FakeServer:
    def __init__(self, clock, public_pem=None):
        self.clock, self.public_pem = clock, public_pem
        self.requests = []  # (method, path, status), in order; never the token
        self.mutation_times = []  # clock time of each write that reached a route
        self.scripted = []  # (status, headers, message) answered before any route, oldest first
        self.routes = []  # (method, compiled path regex, handler(server, match, body, query) -> (status, json))
        self.minted = {}  # installation token -> expiry epoch
        self.graphql_handlers = []  # (substring of the query, handler(server, variables) -> data)
        from tests.factory.fakegh import (  # imported here: the area fakes import this module
            fields,
            files,
            hierarchy,
            issues,
            projects,
            pulls,
        )

        issues.install(self)
        pulls.install(self)
        projects.install(self)
        fields.install(self)
        hierarchy.install(self)
        files.install(self)
        self.route("GET", "/user", lambda srv, m, body, query, headers: srv.user(headers))
        self.route("GET", rf"/users/{APP_SLUG}%5Bbot%5D", lambda srv, m, body, query, headers: (200, dict(APP_BOT)))

    def route(self, method, pattern, handler):
        self.routes.insert(0, (method, re.compile(pattern + "$"), handler))  # a test's own route comes before the area's

    def user(self, headers):
        """GET /user: who the token is. GitHub refuses it to an installation token."""
        if headers["Authorization"] != f"Bearer {MACHINE_BEARER}":
            return 403, {"message": "Resource not accessible by integration"}
        return 200, dict(MACHINE_USER)

    def writer(self, headers):
        """What GitHub says of a comment's author, by the token that wrote it."""
        if headers["Authorization"] == f"Bearer {MACHINE_BEARER}":
            return {"user": dict(MACHINE_USER), "performed_via_github_app": None}
        return {"user": dict(APP_BOT), "performed_via_github_app": {"id": int(APP_ID)}}

    def fail_next(self, n, status, headers=None, message="boom"):
        self.scripted += [(status, headers or {}, message)] * n

    def __call__(self, method, url, headers, body):
        assert url.startswith(API), url
        path, _, query = url[len(API) :].partition("?")
        status, rh, data = self._handle(method, path, query, headers, body)
        self.requests.append((method, path, status))
        return status, {k.lower(): v for k, v in rh.items()}, data if isinstance(data, bytes) else json.dumps(data).encode()

    def _handle(self, method, path, query, headers, raw):
        token = headers["Authorization"].removeprefix("Bearer ")
        body = json.loads(raw) if raw else None
        if self.scripted:
            s, h, m = self.scripted.pop(0)
            return s, h, {"message": m}
        installation = re.fullmatch(r"/app/installations/(\d+)/access_tokens", path)
        if installation:
            return self._mint(token, installation[1])
        if path == "/app":  # the App itself answers only to its JWT
            return (200, {}, {"id": int(APP_ID), "slug": APP_SLUG}) if self._jwt_ok(token) else (401, {}, {"message": "no JWT"})
        if token != MACHINE_BEARER and not (token in self.minted and self.clock.time() < self.minted[token]):
            return 401, {}, {"message": "Bad credentials"}
        if method != "GET":
            self.mutation_times.append(self.clock.time())
        if path == "/graphql":
            for part, handler in self.graphql_handlers:
                if part in body["query"]:
                    try:
                        return 200, {}, {"data": handler(self, body["variables"])}
                    except LookupError as e:  # a handler's way to say GraphQL could not resolve something
                        return 200, {}, {"errors": [{"message": str(e)}]}
            return 200, {}, {"errors": [{"message": "no such query"}]}
        for m, rx, handler in self.routes:
            hit = rx.match(path)
            if m == method and hit:
                st, data = handler(self, hit, body, query, headers)
                return st, {}, data
        return 404, {}, {"message": f"Not Found: {method} {path}"}

    def _mint(self, jwt, installation_id):
        if installation_id != INSTALLATION_ID or not self._jwt_ok(jwt):
            return 401, {}, {"message": "A JSON web token could not be decoded"}
        token = f"fake-installation-token-{len(self.minted) + 1}"
        self.minted[token] = self.clock.time() + 3600
        expires = datetime.fromtimestamp(self.minted[token], UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        return 201, {}, {"token": token, "expires_at": expires}

    def _jwt_ok(self, jwt):
        try:
            head, claims, sig = jwt.split(".")
            c = json.loads(b64url_decode(claims))
            if json.loads(b64url_decode(head)) != {"alg": "RS256", "typ": "JWT"}:
                return False
            if c["iss"] != APP_ID or c["exp"] <= self.clock.time() or c["exp"] - c["iat"] > 660:
                return False
            with tempfile.TemporaryDirectory() as d:
                (Path(d) / "pub").write_text(self.public_pem)
                (Path(d) / "sig").write_bytes(b64url_decode(sig))
                (Path(d) / "data").write_bytes(f"{head}.{claims}".encode())
                r = subprocess.run(
                    ["openssl", "dgst", "-sha256", "-verify", f"{d}/pub", "-signature", f"{d}/sig", f"{d}/data"],
                    check=False,
                    capture_output=True,
                    text=True,
                )
            return "Verified OK" in r.stdout
        except (ValueError, KeyError):
            return False


def make_core(identity="machine-user", **over):
    """(core, server, clock, keychain dict). `over` replaces config values. For `app`, the keychain holds a throwaway private key."""
    clock = Clock()
    priv, pub = make_key()
    keychain = {KEYCHAIN_TOKEN: MACHINE_BEARER, KEYCHAIN_KEY: priv}
    server = FakeServer(clock, pub)
    cfg = {**CFG, "identity": identity, **over}
    core = Core(cfg, transport=server, keychain=keychain.__getitem__, sleep=clock.sleep, clock=clock.time, mono=clock.time)
    return core, server, clock, keychain
