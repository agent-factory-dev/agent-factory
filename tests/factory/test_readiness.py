"""v1 readiness tests, all against the fake server. Run: `tests/run-all.sh --noclaude v1_readiness`."""

import base64
import contextlib
import io
import os
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from control import cli, contracts, pipeline
from delivery import readiness
from github.core import GHError
from tests.factory.fakegh import core as fake

REPO = "lab/demo"
TEMPLATE = (ROOT / "templates" / "site-config.yaml").read_text(encoding="utf-8")
T0 = datetime(2026, 12, 21, 9, 0, tzinfo=UTC)


def setup(workflow=True, ruleset=("ci",), classic=(), branch="main", config=None):
    """(core, server, state): one repo whose CI set-up is `state`, which a test may change as it goes."""
    core, server, _, _ = fake.make_core(retries=0)
    state = {"workflow": workflow, "ruleset": ruleset, "classic": classic, "config": config}
    missing = (404, {"message": "Not Found"})

    def workflows(*_):
        return (200, [{"type": "file", "name": "ci.yml"}]) if state["workflow"] else missing

    def rules(*_):
        if state["ruleset"] is None:  # what GitHub says for a private repo on a free plan
            return 403, {"message": "Upgrade to GitHub Pro or make this repository public to enable this feature."}
        checks = [{"context": c, "integration_id": 1} for c in state["ruleset"]]
        found = [{"type": "deletion"}]
        if checks:
            found.append({"type": "required_status_checks", "parameters": {"required_status_checks": checks}})
        return 200, found

    def protection(*_):
        level = "non_admins" if state["classic"] else "off"
        return 200, {"protection": {"required_status_checks": {"enforcement_level": level, "contexts": list(state["classic"])}}}

    def site_config(*_):
        text = state["config"]
        return missing if text is None else (200, {"content": base64.encodebytes(text.encode()).decode()})

    ref = branch.replace("/", "%2F")
    server.route("GET", f"/repos/{REPO}", lambda *_: (200, {"default_branch": branch}))
    server.route("GET", f"/repos/{REPO}/contents/.github/workflows", workflows)
    server.route("GET", f"/repos/{REPO}/rules/branches/{ref}", rules)
    server.route("GET", f"/repos/{REPO}/branches/{ref}", protection)
    server.route("GET", "/repos/lab/factory-site/contents/factory/config.yaml", site_config)
    return core, server, state


def cfg(**overrides):
    return {"enabled_repos": [REPO], "readiness_overrides": overrides.get("levels", {})}


def test_no_workflow_is_level_0_add_ci():
    got = readiness.measure(setup(workflow=False)[0], REPO)
    assert got.level == 0 and got.why.startswith("add CI"), got


def test_ci_not_required_is_level_0_require_the_check():
    got = readiness.measure(setup(ruleset=())[0], REPO)
    assert got.level == 0 and got.why.startswith("require the check"), got


def test_a_private_repo_on_a_free_plan_is_level_0_and_a_person_merges():
    for workflow in (True, False):  # with no workflow, adding one does not let the factory merge either
        got = readiness.measure(setup(workflow=workflow, ruleset=None)[0], REPO)
        assert got.level == 0 and "a person merges each change" in got.why and "require the check" not in got.why, got
        assert got.why.startswith("add CI") is not workflow, got
        code, out, _ = command(setup(workflow=workflow, ruleset=None)[0], REPO)
        assert code == 0 and out.startswith("0  ") and got.why in out, out


def test_any_other_refusal_is_an_error():
    core, server, _ = setup()
    server.routes = [r for r in server.routes if "rules/branches" not in r[1].pattern]
    server.route("GET", f"/repos/{REPO}/rules/branches/main", lambda *_: (403, {"message": "Resource not accessible"}))
    try:
        readiness.measure(core, REPO)
    except GHError as e:
        assert e.status == 403
    else:
        raise AssertionError("any other 403 must not read as level 0")


def test_required_ci_is_level_1_by_ruleset_or_classic_protection():
    for how in ({"ruleset": ("ci",)}, {"ruleset": (), "classic": ("ci",)}, {"branch": "release/next"}):
        got = readiness.measure(setup(**how)[0], REPO)
        assert got.level == 1 and got.why.endswith(": ci"), (how, got)


def test_config_can_lower_but_not_raise():
    zero, one = readiness.Reading(0, "add CI"), readiness.Reading(1, "CI is required")
    raised = readiness.limit(zero, REPO, cfg(levels={REPO: 1}))
    assert raised.level == 0 and "refused" in raised.why and "add CI" in raised.why
    assert readiness.limit(one, REPO, cfg(levels={REPO: 0})).level == 0
    assert readiness.limit(one, REPO, cfg(levels={REPO.upper(): 0})).level == 0  # GitHub names ignore case
    assert readiness.limit(one, REPO, cfg(levels={"lab/other": 0})) == one
    assert readiness.limit(one, REPO, cfg()) == one


def command(core, *args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.discover()["readiness"].run(list(args), core=core)
    return code, out.getvalue(), err.getvalue()


def test_command_prints_the_level_and_applies_the_site_config():
    code, out, err = command(setup()[0], REPO)  # no site config to be seen: the measured level, and it says so
    assert code == 0 and out.startswith("1  ") and "no site config" in err, out
    head, tail = TEMPLATE.split("readiness_overrides:\n")
    lowered = f"{head}readiness_overrides:\n  {REPO}: 0\n{tail}"
    code, out, _ = command(setup(config=lowered)[0], REPO)
    assert code == 0 and out.startswith("0  config lowers"), out
    raised = lowered.replace(f"{REPO}: 0", f"{REPO}: 1")
    code, out, _ = command(setup(config=raised, workflow=False)[0], REPO)
    assert code == 0 and out.startswith("0  add CI") and "refused" in out, out


def test_command_fails_loudly():
    assert command(None)[0] == 2 and command(None, "no-slash")[0] == 2
    code, out, err = command(setup(config="paused: maybe\n")[0], REPO)  # a broken config could hide a lowered level
    assert code == 1 and out == "" and err
    core, server, _ = setup()
    server.fail_next(1, 500)
    code, out, err = command(core, REPO)
    assert code == 1 and out == "" and "500" in err


def test_gh_cli_reads_json_and_turns_failures_into_gherror():
    rest = cli.discover()["readiness"].GhCli().rest
    old = os.environ["PATH"]
    with tempfile.TemporaryDirectory() as d:
        gh = Path(d) / "gh"
        gh.write_text(
            '#!/bin/sh\n[ "$1 $2" = "api /ok" ] && echo \'{"a": 1}\' && exit 0\n'
            "[ \"$2\" = /gone ] && echo 'gh: Not Found (HTTP 404)' >&2 && exit 1\necho 'no network' >&2; exit 1\n"
        )
        gh.chmod(0o755)
        try:
            os.environ["PATH"] = d
            assert rest("GET", "/ok") == {"a": 1}
            for path, status in (("/gone", 404), ("/down", 0)):
                try:
                    rest("GET", path)
                except GHError as e:
                    assert e.status == status, e
                else:
                    raise AssertionError(path)
        finally:
            os.environ["PATH"] = old


def reads(server):
    return sum(path == f"/repos/{REPO}" for _, path, _ in server.requests)


def hook(core, conf, now):
    ctx = contracts.Ctx(org="lab", cfg=conf, core=core, read_board=list, host="mac", clock=lambda: now)
    pipeline.discover()["readiness"].on_tick(ctx)


def test_stage_measures_on_loop_start_and_once_a_day():
    readiness._measured.clear()
    core, server, state = setup()
    tick = lambda now, c=None: hook(core, c or cfg(), now)  # a new module each time, as in the loop
    assert readiness.current(REPO, cfg()).level == 0  # nothing measured: a human merges
    tick(T0)
    assert reads(server) == 1 and readiness.current(REPO, cfg()).level == 1
    state["ruleset"] = ()  # someone stops requiring CI
    tick(T0 + timedelta(hours=23, minutes=59))
    assert reads(server) == 1
    tick(T0 + timedelta(days=1))
    assert reads(server) == 2 and readiness.current(REPO, cfg()).level == 0
    readiness._measured.clear()  # what a restarted loop process begins with
    tick(T0 + timedelta(days=1, minutes=5))
    assert reads(server) == 3


def test_a_failed_measure_keeps_the_reading_and_is_retried_next_tick():
    readiness._measured.clear()
    core, server, _ = setup()
    hook(core, cfg(), T0)
    server.fail_next(1, 502)
    hook(core, cfg(), T0 + timedelta(days=1))
    assert readiness.current(REPO, cfg()).level == 1
    before = reads(server)
    hook(core, cfg(), T0 + timedelta(days=1, minutes=5))
    assert reads(server) == before + 1


def test_a_reading_that_cannot_be_renewed_is_dropped():
    readiness._measured.clear()
    core, server, _ = setup()
    hook(core, cfg(), T0)
    server.fail_next(1, 403)
    hook(core, cfg(), T0 + timedelta(days=2))
    assert readiness.current(REPO, cfg()).level == 0


def test_repo_names_ignore_case():
    readiness._measured.clear()
    hook(setup()[0], cfg(), T0)
    assert readiness.current(REPO.upper(), cfg()).level == 1


def test_a_config_change_applies_without_a_new_measure():
    readiness._measured.clear()
    core, server, _ = setup()
    hook(core, cfg(), T0)
    assert readiness.current(REPO, cfg(levels={REPO: 0})).level == 0 and reads(server) == 1


if __name__ == "__main__":
    bad = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok   {name}")
            except Exception as e:  # noqa: BLE001
                bad = 1
                print(f"FAIL {name}: {type(e).__name__}: {e}")
    sys.exit(bad)
