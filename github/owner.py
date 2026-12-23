"""GitHub calls as the owner, through their own `gh` login. For org-level setup only (the project, issue fields, issue types).

`OwnerCore` has the same `rest` and `graphql` as core.Core, so the area modules work with either. `gh` holds the login: no token
passes through this process.
"""

import json
import re
import subprocess

from github.core import ConfigError, GHError


def _gh(args, stdin):
    try:
        r = subprocess.run(["gh", "api", *args], input=stdin, check=False, capture_output=True, text=True)
    except FileNotFoundError:
        raise GHError(0, "the gh command is not installed") from None
    return r.returncode, r.stdout, r.stderr


class OwnerCore:
    factory = None  # a core.Core of the site's identity, made by the caller from the site config; only `own` uses it

    def __init__(self, run=_gh):
        self.run = run

    def own(self, comments):
        """Core.own of the factory's identity: this login is not it. A machine user is known only by its token; where that is
        out of reach (a sandbox), no comment is taken for the factory's."""
        try:
            return self.factory.own(comments) if self.factory else []
        except (ConfigError, GHError):
            return []

    def _call(self, args, body, what):
        if body is not None:
            args = [*args, "--input", "-"]
        code, out, err = self.run(args, None if body is None else json.dumps(body))
        if code != 0:
            hit = re.search(r"\(HTTP (\d+)\)", err)
            raise GHError(int(hit[1]) if hit else 0, err.strip() or "gh failed", what)
        return json.loads(out) if out.strip() else {}

    def rest(self, method, path, body=None):
        return self._call(["-X", method, path.removeprefix("/")], body, f"{method} {path}")

    def graphql(self, query, variables=None):
        data = self._call(["graphql"], {"query": query, "variables": variables or {}}, "graphql")
        if data.get("errors"):
            raise GHError(0, "; ".join(e.get("message", "?") for e in data["errors"]), "graphql")
        return data["data"]
