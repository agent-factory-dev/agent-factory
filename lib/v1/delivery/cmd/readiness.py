"""`factory readiness <org>/<repo>`: print the repo's readiness level and what is missing.

Run by hand, so it reads GitHub with the caller's own `gh` login, not the factory's identity."""

import base64
import json
import re
import subprocess
import sys

from lib.v1.control import config
from lib.v1.delivery import readiness
from lib.v1.github.core import GHError

help = "measure a repo's readiness level (0 or 1) and say what is missing"

SITE_CONFIG = "work/contents/factory/config.yaml"  # where every org keeps its site config (SPEC); it cannot be in the config itself


class GhCli:
    """The `rest` call of lib/v1/github/core.py's Core, reads only, through the `gh` command."""

    def rest(self, method, path, body=None, accept=None):
        if method != "GET" or body is not None or accept is not None:
            raise ValueError("GhCli only does plain reads")
        try:
            r = subprocess.run(["gh", "api", path], check=False, capture_output=True, text=True)
        except FileNotFoundError:
            raise GHError(0, "the `gh` command is not installed") from None
        if r.returncode == 0:
            return json.loads(r.stdout)
        status = re.search(r"\(HTTP (\d+)\)", r.stderr)
        raise GHError(int(status[1]) if status else 0, r.stderr.strip(), f"GET {path}")


def site_config(core, org):
    """The org's live site config, or None when it has none yet."""
    try:
        data = core.rest("GET", f"/repos/{org}/{SITE_CONFIG}")
    except GHError as e:
        if e.status == 404:  # lint: ok (HTTP not found: no site config yet)
            return None
        raise
    return config.parse(base64.b64decode(data["content"]).decode("utf-8"), f"{org}/{SITE_CONFIG}")


def run(args, core=None):
    if len(args) != 1 or not re.fullmatch(r"[\w.-]+/[\w.-]+", args[0]):
        print("usage: factory readiness <org>/<repo>", file=sys.stderr)
        return 2
    repo, core = args[0], core or GhCli()
    try:
        cfg = site_config(core, repo.split("/")[0])
        reading = readiness.measure(core, repo)
    except (GHError, config.ConfigError) as e:
        print(f"factory readiness: {e}", file=sys.stderr)
        return 1
    if cfg is None:
        print("note: no site config found (or your gh login cannot see it), so this is the measured level only", file=sys.stderr)
    else:
        reading = readiness.limit(reading, repo, cfg)
    print(f"{reading.level}  {reading.why}")
    return 0
