"""GitHub calls as the owner, through their own `gh` login. For org-level setup only (the project, issue fields, issue types).

`OwnerCore` has the same `rest` and `graphql` as core.Core, so the area modules work with either. `gh` holds the login: no token
passes through this process.
"""

import json
import re
import subprocess
import time

from github.core import GHError, by_app, is_mutation, passing

READ_WAITS = (2, 4, 8)  # lint: ok seconds before a failed read is tried again; there is no site config yet
STEP_WAITS = (5, 10, 20, 30, 60, 60, 60)  # lint: ok seconds before a failed setup is run again


def steadily(do, done, sleep=time.sleep, also=()):
    """do() again while GitHub fails on its side or it raises one of `also`. `do` must look at what is there before it changes
    anything: a write that GitHub answers with an error may still have been done, so no single write is repeated here (see
    setup/boardbuild/fields.py, Creates). `done` is the
    list of changes made so far: the waits start over when a try added to it, so a long setup may meet many such errors."""
    tries, seen = 0, len(set(done))
    while True:
        try:
            return do()
        except (GHError, *also) as e:
            if len(set(done)) > seen:
                tries, seen = 0, len(set(done))
            if tries == len(STEP_WAITS) or (isinstance(e, GHError) and not passing(e)):
                raise
            print(f"GitHub did not answer as it should, trying again in {STEP_WAITS[tries]} s ({e})", flush=True)
            sleep(STEP_WAITS[tries])
            tries += 1


def _gh(args, stdin):
    try:
        r = subprocess.run(["gh", "api", *args], input=stdin, check=False, capture_output=True, text=True)
    except FileNotFoundError:
        raise GHError(0, "the gh command is not installed") from None
    return r.returncode, r.stdout, r.stderr


class OwnerCore:
    app_id = None  # of the site's App, for `own`: the caller takes it from the site config

    def __init__(self, run=_gh, sleep=time.sleep):
        self.run, self.sleep = run, sleep

    def own(self, comments):
        """Core.own, as far as this login can tell: only an App's comments. A machine user is known only by its token, and a
        command that a Claude session may run reads no token of the factory's."""
        return by_app(comments, self.app_id) if self.app_id else []

    def _read(self, call):
        for wait in READ_WAITS:
            try:
                return call()
            except GHError as e:
                if not passing(e):
                    raise
                self.sleep(wait)
        return call()

    def _call(self, args, body, what):
        if body is not None:
            args = [*args, "--input", "-"]
        code, out, err = self.run(args, None if body is None else json.dumps(body))
        if code != 0:
            hit = re.search(r"\bHTTP (\d+)\b", err)
            raise GHError(int(hit[1]) if hit else 0, err.strip() or "gh failed", what)
        return json.loads(out) if out.strip() else {}

    def rest(self, method, path, body=None):
        def call():
            return self._call(["-X", method, path.removeprefix("/")], body, f"{method} {path}")

        return self._read(call) if method == "GET" else call()

    def graphql(self, query, variables=None):
        def call():
            data = self._call(["graphql"], {"query": query, "variables": variables or {}}, "graphql")
            if data.get("errors"):
                raise GHError(0, "; ".join(e.get("message", "?") for e in data["errors"]), "graphql")
            return data["data"]

        return call() if is_mutation(query) else self._read(call)
