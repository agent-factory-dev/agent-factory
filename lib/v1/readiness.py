"""Readiness level of a target repo: measured from GitHub, never declared.

  0  no required CI: the factory opens the PR, a human merges
  1  CI exists and is required on the default branch: the factory may merge on green
The site config's `readiness_overrides` may only lower a level. Level 2 (deploy watching) is not in v1.

The loop calls `refresh` every tick through lib/v1/stages/readiness.py; callers that need a level ask `current`.
Readings are held in memory only, so every loop start measures again.
"""

import logging
from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import quote

from lib.v1.gh.core import GHError

log = logging.getLogger("factory.readiness")

NO_REQUIRED_CI, REQUIRED_CI = 0, 1
EVERY = timedelta(days=1)
WORKFLOWS = ".github/workflows"

_measured = {}  # repo -> (Reading, when it was measured)


@dataclass(frozen=True)
class Reading:
    level: int
    why: str  # what is missing (level 0) or what was found (level 1)


def _has_workflow(core, repo):
    """Is there a workflow file on the default branch? (Needs only contents:read; listing Actions needs one more permission.)"""
    try:
        files = core.rest("GET", f"/repos/{repo}/contents/{WORKFLOWS}")
    except GHError as e:
        if e.status == 404:  # lint: ok (HTTP not found: no such folder)
            return False
        raise
    return any(f["type"] == "file" and f["name"].endswith((".yml", ".yaml")) for f in files)


def _required_checks(core, repo, branch):
    """Names of the checks required on `branch`, from rulesets and from classic branch protection."""
    ref = quote(branch, safe="")
    names = set()
    for rule in core.rest("GET", f"/repos/{repo}/rules/branches/{ref}?per_page=100"):  # active rules only
        if rule["type"] == "required_status_checks":
            names |= {c["context"] for c in rule["parameters"]["required_status_checks"]}
    classic = (core.rest("GET", f"/repos/{repo}/branches/{ref}").get("protection") or {}).get("required_status_checks") or {}
    if classic.get("enforcement_level") != "off":
        names |= set(classic.get("contexts") or [])
    return sorted(names)


def measure(core, repo):
    """Ask GitHub for the level of `repo` ("owner/name"). Raises GHError when GitHub cannot be read."""
    branch = core.rest("GET", f"/repos/{repo}")["default_branch"]
    if not _has_workflow(core, repo):
        return Reading(NO_REQUIRED_CI, f"add CI: no workflow in {WORKFLOWS} on {branch}")
    checks = _required_checks(core, repo, branch)
    if not checks:
        return Reading(NO_REQUIRED_CI, f"require the check: CI exists but {branch} does not require it")
    return Reading(REQUIRED_CI, f"CI is required on {branch}: {', '.join(checks)}")


def limit(reading, repo, cfg):
    """`reading` with the site config's override for `repo` applied. An override above the measured level is refused."""
    overrides = {name.lower(): level for name, level in cfg["readiness_overrides"].items()}  # GitHub names ignore case
    asked = overrides.get(repo.lower())
    if asked is None or asked == reading.level:
        return reading
    if asked > reading.level:
        return Reading(reading.level, f"{reading.why} (config asks for {asked}: refused, config can only lower a level)")
    return Reading(asked, f"config lowers it from the measured {reading.level}")


def refresh(core, cfg, now):
    """Measure each enabled repo not measured yet, or last measured a day or more before `now`.

    When GitHub cannot be read the last reading stays and the next tick tries again."""
    for repo in cfg["enabled_repos"]:
        if repo in _measured and now - _measured[repo][1] < EVERY:
            continue
        try:
            _measured[repo] = (measure(core, repo), now)
        except GHError as e:
            log.warning("readiness of %s not measured: %s", repo, e)


def current(repo, cfg):
    """The level to act on now. A repo with no reading is level 0, so a human merges."""
    if repo not in _measured:
        return Reading(NO_REQUIRED_CI, "not measured yet")
    return limit(_measured[repo][0], repo, cfg)
