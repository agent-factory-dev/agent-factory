"""GitHub calls as the owner, through their own `gh` login. For org-level setup only (the project, issue fields, issue types).

`OwnerCore` has the same `rest` and `graphql` as core.Core, so the area modules work with either. `gh` holds the login: no token
passes through this process.
"""

import json
import re
import subprocess

from github.core import GHError, by_app


def _gh(args, stdin):
    try:
        r = subprocess.run(["gh", "api", *args], input=stdin, check=False, capture_output=True, text=True)
    except FileNotFoundError:
        raise GHError(0, "the gh command is not installed") from None
    return r.returncode, r.stdout, r.stderr


class OwnerCore:
    app_id = None  # of the site's App, for `own`: the caller takes it from the site config

    def __init__(self, run=_gh):
        self.run = run

    def own(self, comments):
        """Core.own, as far as this login can tell: only an App's comments. A machine user is known only by its token, and a
        command that a Claude session may run reads no token of the factory's."""
        return by_app(comments, self.app_id) if self.app_id else []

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
