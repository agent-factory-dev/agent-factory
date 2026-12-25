"""v1 GitHub core tests, all against the fake server. Run: `tests/run-all.sh --noclaude v1_gh_core`."""

import contextlib
import io
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from control import contracts
from github import core as ghcore
from github import fields, issues, pulls
from tests.factory.fakegh import core as fake

REPO = "lab/factory-site"


def raises(exc, fn, *a, **k):
    try:
        fn(*a, **k)
    except exc as e:
        return e
    raise AssertionError(f"{getattr(fn, '__name__', fn)} did not raise {exc.__name__}")


def test_both_identities_work_and_switch_by_config():
    for identity in ("machine-user", "app"):
        c, server, _, _ = fake.make_core(identity)
        n = issues.create(c, REPO, "t", "b")["number"]
        assert n == 1 and server.requests[-1] == ("POST", f"/repos/{REPO}/issues", 201), identity
    c, server, _, _ = fake.make_core("app")
    issues.create(c, REPO, "t", "b")
    assert server.requests[0][1] == f"/app/installations/{fake.INSTALLATION_ID}/access_tokens" and len(server.minted) == 1
    c, server, _, _ = fake.make_core("machine-user")
    issues.create(c, REPO, "t", "b")
    assert not server.minted  # the machine user never mints
    raises(ghcore.ConfigError, fake.make_core, "robot")
    raises(ghcore.ConfigError, ghcore.Core, {})


def test_app_jwt_is_signed_with_a_throwaway_key_and_a_wrong_key_is_refused():
    c, _, _, _ = fake.make_core("app")
    issues.create(c, REPO, "t", "b")  # the fake verified the RS256 signature with the public half
    other_priv, _ = fake.make_key()
    c2, _, _, kc2 = fake.make_core("app")
    kc2[fake.KEYCHAIN_KEY] = other_priv  # signed by a key the server does not know
    e = raises(ghcore.GHError, issues.create, c2, REPO, "t", "b")
    assert e.status == 401
    kc2[fake.KEYCHAIN_KEY] = "not a key"
    raises(ghcore.ConfigError, issues.create, c2, REPO, "t", "b")


def test_app_token_is_cached_then_refreshed_before_expiry():
    c, server, clock, _ = fake.make_core("app", min_mutation_spacing_s=0)
    issues.create(c, REPO, "t", "b")
    issues.create(c, REPO, "t2", "b")
    assert len(server.minted) == 1
    clock.now += 3600 - 300 - 1  # just before the margin
    issues.create(c, REPO, "t3", "b")
    assert len(server.minted) == 1
    clock.now += 2  # inside the margin: refreshed before it can expire
    issues.create(c, REPO, "t4", "b")
    assert len(server.minted) == 2
    # a token GitHub revoked early: one 401 mints a fresh one and the call succeeds
    server.minted.clear()
    issues.create(c, REPO, "t5", "b")
    assert len(server.minted) == 1


def test_machine_token_is_read_at_call_time():
    c, _, _, keychain = fake.make_core("machine-user")
    issues.create(c, REPO, "t", "b")
    keychain[fake.KEYCHAIN_TOKEN] = "rotated"
    e = raises(ghcore.GHError, issues.create, c, REPO, "t", "b")
    assert e.status == 401  # the new keychain value was used at once
    keychain[fake.KEYCHAIN_TOKEN] = fake.MACHINE_BEARER
    issues.create(c, REPO, "t", "b")


def test_logs_and_errors_hold_no_token():
    secrets = []
    stream, buf = logging.StreamHandler(io.StringIO()), io.StringIO()
    stream.stream = buf
    root = logging.getLogger()
    old = root.level
    root.addHandler(stream)
    root.setLevel(logging.DEBUG)
    out, err = io.StringIO(), io.StringIO()
    texts = []
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            for identity in ("app", "machine-user"):
                c, server, _, keychain = fake.make_core(identity)
                secrets += [fake.MACHINE_BEARER, keychain[fake.KEYCHAIN_KEY]]
                i = issues.create(c, REPO, "t", "b", issue_type="Task")
                issues.comment(c, REPO, i["number"], "hi")
                server.fail_next(2, 503)  # retries are logged too
                issues.close(c, REPO, i["number"], "completed")
                server.fail_next(1, 403, {"retry-after": "3"}, "You have exceeded a secondary rate limit")
                issues.get(c, REPO, i["number"])
                server.fail_next(9, 500)  # an error path: the message must not carry the token either
                texts.append(str(raises(ghcore.GHError, issues.get, c, REPO, i["number"])))
                keychain[fake.KEYCHAIN_KEY] = "garbage"
                c._token = None
                if identity == "app":
                    texts.append(str(raises(ghcore.ConfigError, issues.get, c, REPO, 1)))
                secrets += list(server.minted)
                for r in server.requests:
                    texts.append(repr(r))
    finally:
        root.removeHandler(stream)
        root.setLevel(old)
    everything = buf.getvalue() + out.getvalue() + err.getvalue() + "\n".join(texts)
    assert "minted" in everything and "retry" in everything  # the capture really saw the run
    jwt_part = "eyJ"  # every JWT starts with a base64 header
    assert jwt_part not in everything
    for s in secrets:
        for piece in {s, *[ln for ln in s.splitlines() if len(ln) > 20]}:
            assert piece not in everything, "a secret reached the output"


def test_retry_on_5xx_and_secondary_limits_then_gives_up():
    c, server, clock, _ = fake.make_core()
    server.fail_next(2, 502)
    assert issues.create(c, REPO, "t", "b")["number"] == 1
    assert clock.sleeps[:2] == [2, 4]  # retry_base_s * 2^n
    clock.sleeps.clear()
    server.fail_next(1, 403, {"retry-after": "7"}, "secondary rate limit")
    issues.get(c, REPO, 1)
    assert clock.sleeps == [7.0]  # Retry-After wins
    clock.sleeps.clear()
    server.fail_next(1, 403, {}, "You have exceeded a secondary rate limit.")
    issues.get(c, REPO, 1)
    assert clock.sleeps == [2]
    server.scripted.clear()
    server.fail_next(4, 500)  # retries=3 means 4 tries, then it gives up
    e = raises(ghcore.GHError, issues.get, c, REPO, 1)
    assert e.status == 500 and not server.scripted
    for status in (404, 422, 403):  # these are not retried
        before = len(clock.sleeps)
        server.fail_next(1, status, {}, "nope")
        assert raises(ghcore.GHError, issues.get, c, REPO, 1).status == status
        assert len(clock.sleeps) == before


def test_spacing_between_mutations_only():
    c, server, clock, _ = fake.make_core(min_mutation_spacing_s=5)
    issues.create(c, REPO, "a", "b")
    issues.create(c, REPO, "b", "b")
    issues.comment(c, REPO, 1, "x")
    gaps = [b - a for a, b in zip(server.mutation_times, server.mutation_times[1:], strict=False)]
    assert len(gaps) == 2 and all(g >= 5 for g in gaps), gaps
    clock.sleeps.clear()
    for _ in range(5):
        issues.get(c, REPO, 1)  # reads are never delayed
    assert clock.sleeps == []
    clock.now += 100  # a long gap needs no wait
    issues.create(c, REPO, "c", "b")
    assert clock.sleeps == []
    # a retried write is spaced too
    server.fail_next(1, 500)
    issues.create(c, REPO, "d", "b")
    assert server.mutation_times[-1] - server.mutation_times[-2] >= 5


def test_graphql_queries_and_errors():
    c, _, clock, _ = fake.make_core()
    raises(ghcore.GHError, c.graphql, "query { nothing }")
    # a mutation behind a comment line is still a write, so it is spaced
    m = "# why\nmutation($id: ID!) { updatePullRequestBranch(input: {pullRequestId: $id}) { pullRequest { id } } }"
    c.graphql(m, {"id": "x"})
    t = clock.now
    c.graphql(m, {"id": "y"})
    assert clock.now - t >= fake.CFG["min_mutation_spacing_s"]


def test_graphql_asks_again_when_github_answers_with_its_own_fault():
    c, _server, clock, _ = fake.make_core(min_mutation_spacing_s=0)
    fault = {"errors": [{"message": "Something went wrong while executing your query on 2026-01-01T00:00:00Z."}]}
    left, real = [2], c._send

    def send(*args, **kw):
        if left[0]:
            left[0] -= 1
            return fault
        return {"data": {"ok": 1}} if args[1] == "/graphql" else real(*args, **kw)

    c._send = send
    assert c.graphql("query X { x }") == {"ok": 1} and clock.sleeps == [2, 4]
    left[0] = 1
    raises(ghcore.GHError, c.graphql, "mutation X { x }")  # it may have been done
    assert clock.sleeps == [2, 4]


def test_config_is_checked_and_urls_are_closed():
    raises(ghcore.ConfigError, fake.make_core, "app", jwt_ttl_s=601)
    raises(ghcore.ConfigError, fake.make_core, "machine-user", api_url="http://api.fake.test")
    c, _, _, _ = fake.make_core()
    raises(ValueError, c.rest, "GET", "https://evil.test/x")  # the token only goes to the configured host


def test_app_401_after_revoke_recovers_even_with_no_retries():
    c, server, _, _ = fake.make_core("app", retries=0, min_mutation_spacing_s=0)
    issues.create(c, REPO, "t", "b")
    server.minted.clear()  # revoked: the refresh costs no retry, so retries=0 still recovers
    assert issues.create(c, REPO, "t", "b")["number"] == 2
    server.fail_next(2, 401)  # a 401 right after a refresh is a plain GHError, not a crash
    assert raises(ghcore.GHError, issues.create, c, REPO, "t", "b").status == 401


def test_retry_after_may_be_a_date_and_checks_are_paged():
    c, server, clock, _ = fake.make_core()
    server.fail_next(1, 429, {"retry-after": "Wed, 21 Oct 2026 07:28:00 GMT"})
    issues.create(c, REPO, "t", "b")
    assert clock.sleeps == [2]  # an unreadable Retry-After falls back to the backoff
    pr = pulls.open_pr(c, REPO, "h", "main", "t", "b")
    server.check_runs[(REPO, pr["head"]["sha"])] = [{"name": f"c{i}", "status": "completed", "conclusion": "success"} for i in range(250)]
    assert len(pulls.checks(c, REPO, pr["head"]["sha"])) == 250


def test_issues():
    c, server, _, _ = fake.make_core()
    i = issues.create(c, REPO, "Title", "Body", issue_type="Bug", assignees=["factory-bot"])
    assert i["type"] == {"name": "Bug"} and i["assignees"] == [{"login": "factory-bot"}] and i["title"] == "Title"
    n = i["number"]
    assert issues.edit_body(c, REPO, n, "New body")["body"] == "New body" == server.issues[(REPO, n)]["body"]
    cm = issues.comment(c, REPO, n, "claim")
    assert issues.edit_comment(c, REPO, cm["id"], "lease")["body"] == "lease" == server.comments[cm["id"]]["body"]
    assert len(server.comments) == 1  # edited in place, not a second comment
    assert [a["login"] for a in issues.assign(c, REPO, n, ["a", "factory-bot"])["assignees"]] == ["factory-bot", "a"]
    done = issues.close(c, REPO, n, "not_planned")
    assert done["state"] == "closed" and done["state_reason"] == "not_planned"
    for reason in ("completed", "duplicate"):
        j = issues.create(c, REPO, "x", "y")["number"]
        assert issues.close(c, REPO, j, reason)["state_reason"] == reason
    raises(ValueError, issues.close, c, REPO, n, "because")
    assert raises(ghcore.GHError, issues.get, c, REPO, 999).status == 404
    assert raises(ghcore.GHError, issues.edit_comment, c, REPO, 1, "x").status == 404


def test_list_all_has_open_and_closed_with_their_issue_fields():
    c, server, _, _ = fake.make_core()
    for i in range(101):  # two pages
        issues.create(c, REPO, f"t{i}", "b")
    issues.close(c, REPO, 1, "completed")
    fields.create_issue_field(c, "lab", "Confidence", "single_select", ["low", "medium"])
    known = fields.list_issue_fields(c, "lab")
    fields.set_issue_field_values(c, REPO, 2, {known[0]["id"]: "medium"})
    pulls.open_pr(c, REPO, "b", "main", "a PR", "x")
    rows = issues.list_all(c, REPO)
    assert [r["number"] for r in rows] == list(range(1, 102)) and not any(r["title"] == "a PR" for r in rows)
    assert rows[0]["state"] == "closed" and rows[0]["closed_at"] and rows[1]["closed_at"] is None and rows[1]["updated_at"]
    assert fields.by_name(rows[1]["issue_field_values"], known) == {"Confidence": "medium"} and rows[2]["issue_field_values"] == []
    closed = rows[0]["closed_at"]
    server.now = lambda: contracts.when("2030-01-01T00:00:00+00:00")
    issues.edit_body(c, REPO, 1, "edited after it was closed")
    assert issues.list_all(c, REPO)[0]["closed_at"] == closed


def test_pulls():
    c, server, _, _ = fake.make_core()
    pr = pulls.open_pr(c, REPO, "v1r/x", "main", "Add x", f"Closes {REPO}#1")
    n = pr["number"]
    assert pr["head"]["ref"] == "v1r/x" and pulls.get(c, REPO, n)["state"] == "open"
    assert pulls.diff(c, REPO, n).startswith("diff --git a/v1r/x")
    sha = pr["head"]["sha"]
    assert pulls.checks(c, REPO, sha) == [] and pulls.checks_state([]) == "pending"
    server.check_runs[(REPO, sha)] = [
        {"name": "lint", "status": "completed", "conclusion": "success"},
        {"name": "test", "status": "in_progress", "conclusion": None},
    ]
    runs = pulls.checks(c, REPO, sha)
    assert [r["name"] for r in runs] == ["lint", "test"] and pulls.checks_state(runs) == "pending"
    runs[1].update(status="completed", conclusion="failure")
    assert pulls.checks_state(runs) == "failure"
    runs[1]["conclusion"] = "skipped"
    assert pulls.checks_state(runs) == "success"
    pulls.rebase_update(c, REPO, n)
    assert server.rebased == [pr["node_id"]]
    raises(ghcore.GHError, pulls.rebase_update, c, REPO, 77)  # no such PR: GraphQL has no pullRequest to read
    e = raises(ghcore.GHError, pulls.squash_merge, c, REPO, n, sha="stale")
    assert e.status == 409 and not server.merged
    assert pulls.squash_merge(c, REPO, n, title="Add x (#1)", sha=sha)["merged"]
    assert server.merged == [(REPO, n, "squash")] and server.pulls[(REPO, n)]["merged"]
    assert raises(ghcore.GHError, pulls.squash_merge, c, REPO, 55).status == 404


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
