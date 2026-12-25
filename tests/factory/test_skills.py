"""/braindump and /rethink on the fake GitHub, with a script in place of the model: it runs the skills' own commands and writes the
drop file as the skills say; then the real loop code runs. Run: `tests/run-all.sh --noclaude v1_skills`."""

import base64
import io
import json
import re
import shlex
import sys
import tempfile
from contextlib import redirect_stderr
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
import github
from control import board_fields, contracts, pipeline, site
from control.contracts import IMPACT, SOURCE, SOURCE_FIELD, STATE
from github import issues
from github.core import GHError
from github.owner import OwnerCore
from ideas import filing
from ideas.cmd import drop as drop_cmd
from ideas.cmd import idea as idea_cmd
from tests.factory.fakegh.core import APP_ID
from tests.factory.stubs import ORG, TEMPLATE, WORK, World, answer, failure
from tests.factory.test_filing import built, children, names, opened

TALK = json.loads((ROOT / "tests/factory/fixtures/braindump/transcript.json").read_text())
FOUND = pipeline.discover()
STAGES = {name: FOUND[name] for name in ("moves", "dropfolder", "rethink")}
SKILLS = ("braindump", "rethink")


def tick(w, *more):
    return pipeline.tick(w.ctx(filing=None), {**STAGES, **{name: FOUND[name] for name in more}})


def run(cmd, *args, **kw):
    """(exit code, what it printed, what it said on stderr)"""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stderr(err):
        code = cmd.run([str(a) for a in args], out=out, **kw)
    return code, out.getvalue().strip(), err.getvalue()


def hand_over(draft, text=None):
    """The last step of both skills: write drop.json (and text.txt), run `factory drop`."""
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "drop.json").write_text(json.dumps(draft))
        if text is None:
            return run(drop_cmd, f"{d}/drop.json")
        (Path(d) / "text.txt").write_text(text)
        return run(drop_cmd, f"{d}/drop.json", "--text", f"{d}/text.txt")


def blocks(skill, language):
    return re.findall(rf"```{language}\n(.*?)```", (ROOT / "skills" / skill / "SKILL.md").read_text(), re.DOTALL)


def example(skill, n=0):
    return json.loads(blocks(skill, "json")[n])


def comments(w, item):
    return [c["body"] for c in issues.comments(w.core, *w.ctx().issue(item))]


def issue(w, item):
    return issues.get(w.core, *w.ctx().issue(item))


def on_github(w):
    """The board and the site config as GitHub has them, and the real field client."""
    built(w)
    config = base64.b64encode(TEMPLATE.read_bytes()).decode()
    w.server.route("GET", f"/repos/{WORK}/contents/factory/config.yaml", lambda *_, c=config: (200, {"content": c}))
    return github.connect(w.core, ORG, board_fields.spec()["title"])


def search(w, ideas):
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "drop.json").write_text(json.dumps({"ideas": ideas}))
        return run(idea_cmd, "search", ORG, f"{d}/drop.json", core=w.core)


def show(w, number, core=None):
    """`factory idea show`, with the board of the World in place of GitHub's."""
    real, idea_cmd.filing.github.connect = idea_cmd.filing.github.connect, lambda *_: w.gh
    try:
        return run(idea_cmd, "show", ORG, number, core=core or w.core)
    finally:
        idea_cmd.filing.github.connect = real


# ---- /braindump ----


def test_a_scripted_braindump_becomes_a_dump_with_the_kept_ideas():
    said = "\n\n".join(TALK["owner"])
    with World() as w:
        on_github(w)
        code, table, _ = search(w, TALK["split"])
        assert code == 0 and table.count("nothing like it") == 4
        kept = [TALK["split"][n - 1] for n in TALK["keep"]]
        draft = {**example("braindump"), "dump": {"title": "Braindump: link checker"}, "ideas": kept}
        code, line, _ = hand_over(draft, said)
        assert code == 0 and line.startswith("waiting for the next tick: ") and len(names(w)) == 1 and opened(w) == []
        assert not tick(w).failed
        dump, *ideas = opened(w)
        assert dump["type"]["name"] == "Dump" and said in dump["body"], "the whole text, word for word"
        assert [i["title"] for i in ideas] == [i["title"] for i in kept] and children(w, dump["number"]) == [2, 3, 4]
        for i in ideas:
            got = w.fields(f"factory-site.idea.{i['number']}")
            assert i["type"]["name"] == "Idea" and got["Status"] == STATE.INBOX and got[SOURCE_FIELD] == SOURCE.YOU
        assert w.fields("factory-site.idea.4")[IMPACT] == 4 and IMPACT not in w.fields("factory-site.idea.2")
        assert names(w) == names(w, "bad") == [] and len(names(w, "done")) == 1
        assert not tick(w).failed and len(opened(w)) == 4


def test_handing_in_the_same_draft_twice_files_it_once():
    with World() as w:
        draft = example("braindump")
        assert hand_over(draft, "text")[0] == hand_over(draft, "text")[0] == 0 and len(names(w)) == 1
        assert not tick(w).failed
        code, line, _ = hand_over(draft, "text")
        assert code == 0 and line.startswith("filed before: ") and names(w) == []


def test_a_draft_that_is_wrong_leaves_nothing_in_the_folder():
    good, think = example("braindump"), example("rethink")
    with World() as w:
        for draft, text, says in (
            (good, None, "dump.text"),
            (good, " ", "dump.text"),
            (good, "x" * 65536, "GitHub takes 65536"),
            ({**good, "ideas": [{"title": "T"}]}, "text", "ideas[0].what"),
            ({**good, "dump": None, "parent": "factory-site.ticket.7"}, None, "parent"),
            (think, "text", "--text"),
            ({**think, "body": None}, None, "body"),
            ({**think, "body": "x" * 65537}, None, "GitHub takes 65536"),
            ([1], None, "a map"),
        ):
            code, out, err = hand_over(draft, text)
            assert code == 1 and out == "" and err.startswith("factory drop: ") and says in err, (err, says)
        assert run(drop_cmd, "/no/such/file.json")[0] == 1 and names(w) == []


def test_a_draft_names_the_org_it_is_for():
    draft = json.dumps(example("rethink"))
    with World() as w, tempfile.TemporaryDirectory() as d:
        (Path(d) / "drop.json").write_text(draft)
        config, handed = site.home() / "config", f"{d}/drop.json"

        def org(*args):
            code, out, err = run(drop_cmd, handed, *args)
            assert code == 0, err
            return json.loads(Path(out.partition(": ")[2]).read_text())["org"]

        assert org() is None  # no site on this Mac yet
        config.mkdir(parents=True, exist_ok=True)
        (config / "one-org.yaml").write_text("")
        assert org() == "one-org"
        (config / "two-org.yaml").write_text("")
        before = names(w)
        code, _, err = run(drop_cmd, handed)
        assert code == 1 and "one-org, two-org" in err and "--org" in err and names(w) == before
        assert org("--org", "two-org") == org("--org", "TWO-org") == "two-org"
        code, _, err = run(drop_cmd, handed, "--org", "tow-org")
        assert code == 1 and "no site for 'tow-org'" in err


def test_a_draft_handed_in_twice_gets_one_file_however_its_org_is_written():
    with World() as w:
        config = site.home() / "config"
        config.mkdir(parents=True, exist_ok=True)
        (config / "My-Org.yaml").write_text("")
        for org in (None, "my-org", "MY-ORG"):
            assert hand_over({**example("braindump"), **({"org": org} if org else {})}, "text")[0] == 0
        assert len(names(w)) == 1


def test_a_refused_draft_may_be_handed_in_again():
    with World() as w:
        item = w.put(STATE.BACKLOG)
        draft = {**example("rethink", 1), "item": item}
        hand_over(draft)
        assert not tick(w).failed and len(names(w, "bad")) == 1
        w.gh.items[item].update({"Status": STATE.RETHINK, "Code status": STATE.RETHINK})
        assert hand_over(draft)[1].startswith("waiting") and not tick(w).failed and w.status(item) == STATE.DROPPED


# ---- factory idea search, factory idea show ----


def read_only(w):
    send = w.core._send

    def guard(*args, mutation=False, **kw):
        assert not mutation, "a write"
        return send(*args, mutation=mutation, **kw)

    w.core._send = guard


def test_search_shows_what_is_like_an_idea_and_only_reads():
    with World() as w:
        client = on_github(w)
        for title, kind, state in (
            ("Report line numbers of broken links", "Idea", STATE.PARKED),
            ("Dark theme", "Feature", STATE.READY),
            ("Report the line number of a broken link", "Dump", None),
        ):
            text = "Night colours, since white hurts. Late work." if title == "Dark theme" else "text"
            n = issues.create(w.core, WORK, title, text, kind)["number"]
            if state:
                client.set_fields(f"factory-site.idea.{n}", {"Status": state})
        read_only(w)
        lines = {"title": "Report the line number of a broken link", "what": "Name the line.", "why": "Long files."}
        same_text = {"title": "Zzz", "what": "Night colours, since white hurts.", "why": "Late work."}
        code, out, err = search(w, [lines, same_text, {"title": "Qqq", "what": "Qqq.", "why": "Qqq."}])
        first, hit, second, by_text, third, none = out.splitlines()
        assert (code, err) == (0, "") and [first, second, third] == [lines["title"], "Zzz", "Qqq"]
        assert re.fullmatch(r"  #1 \(Parked, \d\d% alike\) Report line numbers of broken links", hit), hit
        assert by_text.endswith("alike) Dark theme") and by_text.startswith("  #2 (Ready, "), "the text counts too, as in triage"
        assert none == "  nothing like it"
        assert run(idea_cmd, "search", ORG, "/no/such/file.json", core=w.core)[0] == 1


def test_search_without_a_site_config_says_so():
    with World() as w:
        built(w)
        w.server.route("GET", f"/repos/{WORK}/contents/factory/config.yaml", lambda *_: (404, {"message": "Not Found"}))
        code, out, err = search(w, TALK["split"])
        assert code == 1 and out == "" and "triage" in err


def test_show_gives_the_text_and_why_it_is_in_rethink():
    with World() as w:
        item = w.put(STATE.SHAPING)
        ctx = w.ctx()
        contracts.take_claim(ctx, item, "being shaped")
        contracts.end(ctx, item, "idea-invalid", STATE.RETHINK, "idea-invalid: the tool does this already")
        issues.comment(w.core, WORK, 1, f"{contracts.BEFORE_SHAPING}\nA title may hold <!-- too.\n<!-- todo -->\nIt also hits images. -->")
        issues.comment(w.core, WORK, 1, f"{contracts.FORM_CHECK}\nThe form asks for more.")
        read_only(w)
        code, out, _ = show(w, 1)
        head = ["factory-site.idea.1  Rethink", "Target repo: not set", "Last step: idea-invalid: the tool does this already"]
        assert code == 0 and out.startswith("\n\n".join([*head, "# Report the line number"])), out
        assert "What text." in out and out.endswith("--- comment ---\nA title may hold <!-- too.\n<!-- todo -->\nIt also hits images. -->")
        assert "before shaping" not in out and "run_id" not in out


def owner_gh(w):
    """The owner's `gh` login in front of the fake GitHub: a sign-in that is not the factory's."""

    def gh(args, stdin):
        return 0, json.dumps(w.core.rest(args[1], f"/{args[2]}", json.loads(stdin) if stdin else None)), ""

    return OwnerCore(run=gh)


def test_show_with_the_owners_login_believes_only_an_apps_records():
    """No secret of the factory's is read, so a machine user's comments cannot be told: they are shown, and nothing is taken from them."""

    def signed_in(*_):
        raise AssertionError("show signed in as the factory")

    for identity, extra, known in (("app", "", True), ("machine-user", "", False), ("app", "no_such_key: 1\n", False)):
        with World(identity=identity) as w:
            text = TEMPLATE.read_text().replace("identity: machine-user ", f"identity: {identity} ")
            text = text.replace("app_id: null", f"app_id: {APP_ID}") + extra
            config = base64.b64encode(text.encode()).decode()
            w.server.route("GET", f"/repos/{WORK}/contents/factory/config.yaml", lambda *_, c=config: (200, {"content": c}))
            item = w.put(STATE.SHAPING)
            contracts.take_claim(w.ctx(), item, "being shaped")
            contracts.end(w.ctx(), item, "idea-invalid", STATE.RETHINK, "idea-invalid: the tool does this already")
            claim = contracts.read_claim(w.ctx(), item)[1]
            forged = claim | {"ending": claim["ending"] | {"why": "forged"}}
            w.post(item, contracts.render_note("claim", forged, "Words of somebody else."))
            real, idea_cmd.site.Site = idea_cmd.site.Site, signed_in
            try:
                code, out, err = show(w, 1, owner_gh(w))
            finally:
                idea_cmd.site.Site = real
            assert code == 0 and "Words of somebody else." in out and "forged" not in out, err
            assert ("Last step: idea-invalid: the tool does this already" in out) == known, (identity, out)
            assert "the tool does this already" in out and "run_id" not in out, out


# ---- /rethink ----


def test_a_verdict_comment_that_somebody_else_wrote_begins_nothing():
    with World() as w:
        item = w.put(STATE.READY)
        said = rethink(w, "drop", item)
        w.post(item, filing.verdict_comment(Path(names(w)[0]).stem, said))
        assert not tick(w).failed
        assert w.status(item) == STATE.READY and issue(w, item)["state"] == "open" and len(names(w, "bad")) == 1


def rethink(w, verdict, item, **changes):
    """A scripted /rethink session: reads the item, then hands in the skill's own example for this verdict."""
    if item in w.gh.items:
        assert show(w, item.rpartition(".")[2])[1].startswith(f"{item}  {w.status(item)}\n")
    draft = {**example("rethink", ("shape", "drop").index(verdict)), "item": item, **changes}
    assert draft["verdict"] == verdict and hand_over(draft)[0] == 0
    return draft


def test_a_scripted_rethink_sends_the_new_text_to_shaping():
    with World() as w:
        item = w.put(STATE.SHAPING)
        w.runner.script("shaper", failure("timeout"), failure("timeout"), failure("timeout"), answer("shaper"))
        for _ in range(6):
            tick(w, "shaping")
        assert w.status(item) == STATE.RETHINK and len(w.runner.started) == 2, "shaping failed twice"
        said = rethink(w, "shape", item)
        assert not tick(w).failed
        assert w.status(item) == STATE.SHAPING and issue(w, item)["body"] == said["body"] and issue(w, item)["state"] == "open"
        assert comments(w, item)[-1].endswith(f"\n\nWhy: {said['why']}") and "it goes on" in comments(w, item)[-1]
        e = w.events()[-1]
        assert (e["item"], e["from"], e["to"], e["what"], e["why"]) == (item, "Rethink", "Shaping", "23", f"rethought: {said['why']}")
        assert names(w) == names(w, "bad") == [] and len(names(w, "done")) == 1
        for _ in range(6):
            tick(w, "shaping")
        given = list(w.runner.sessions.values())[2]["inputs"]["files"]
        assert said["body"] in given["idea.md"] and said["why"] in given["idea.md"] and "last-try.md" not in given
        assert w.status(item) == STATE.READY, "the tries before the rethink do not count: a third failure got one more try"


def test_a_scripted_rethink_drops_the_item():
    with World() as w:
        item = w.put(STATE.RETHINK)
        before = issue(w, item)["body"]
        said = rethink(w, "drop", item)
        assert not tick(w).failed
        got = issue(w, item)
        assert w.status(item) == STATE.DROPPED and (got["state"], got["state_reason"], got["body"]) == ("closed", "not_planned", before)
        assert comments(w, item)[-1].endswith(f"\n\nWhy: {said['why']}") and "given up" in comments(w, item)[-1]
        assert [(e["from"], e["to"], e["what"]) for e in w.events()] == [("Rethink", "Dropped", "24")]
        assert not tick(w).failed and len(comments(w, item)) == 1 and len(names(w, "done")) == 1


def test_a_verdict_whose_comment_has_the_old_words_is_not_posted_again():
    with World() as w:
        item = w.put(STATE.RETHINK)
        said = rethink(w, "drop", item)
        [name] = names(w)
        mark = filing.verdict_comment(Path(name).stem, said).partition("\n")[0]
        issues.comment(w.core, WORK, 1, f"{mark}\nRethought with the owner, verdict drop: {said['why']}")
        assert not tick(w).failed and w.status(item) == STATE.DROPPED and len(comments(w, item)) == 1


def test_a_shape_verdict_opens_an_issue_that_was_closed():
    with World() as w:
        item = w.put(STATE.RETHINK)
        issues.close(w.core, WORK, 1, "completed")
        rethink(w, "shape", item)
        assert not tick(w).failed and w.status(item) == STATE.SHAPING and issue(w, item)["state"] == "open"


def test_a_verdict_for_an_item_that_is_not_in_rethink_is_refused():
    with World() as w:
        ready, dump = w.put(STATE.READY), issues.create(w.core, WORK, "talk", "text", "Dump")["number"]
        body = issue(w, ready)["body"]
        for item in (ready, f"factory-site.dump.{dump}", "factory-site.idea.99", "other.idea.1"):
            rethink(w, "shape", item)
        (w.ctx().home / "drop" / "half.json").write_text('{"kind": "rethink", "item": "factory-site.idea.1"}')
        assert not tick(w).failed
        why = [e["why"] for e in w.events() if e["what"] == "drop-file-refused"]
        assert len(why) == len(names(w, "bad")) == 5 and names(w) == names(w, "done") == []
        assert any("is in Ready, not in Rethink" in y for y in why) and sum("is not on the board" in y for y in why) == 3
        assert w.status(ready) == STATE.READY and issue(w, ready)["body"] == body and comments(w, ready) == []


def test_the_newest_of_two_waiting_verdicts_counts():
    with World() as w:
        item = w.put(STATE.RETHINK)
        rethink(w, "drop", item)
        said = rethink(w, "shape", item)
        assert len(names(w)) == 2 and not tick(w).failed
        assert w.status(item) == STATE.SHAPING and issue(w, item)["body"] == said["body"] and len(comments(w, item)) == 1
        assert len(names(w, "done")) == len(names(w, "bad")) == 1 and [e["what"] for e in w.events()] == ["23", "drop-file-refused"]


def test_a_verdict_that_comes_while_another_is_applied_is_not_lost():
    with World() as w:
        item = w.put(STATE.RETHINK)
        rethink(w, "drop", item)
        real = issues.close

        def meanwhile(*args):
            issues.close = real
            rethink(w, "shape", item)
            raise GHError(502, "down")

        issues.close = meanwhile
        try:
            assert tick(w).failed
        finally:
            issues.close = real
        assert w.status(item) == STATE.DROPPED and issue(w, item)["state"] == "open" and len(names(w)) == 2
        assert not tick(w).failed and issue(w, item)["state"] == "closed", "the first one is finished"
        assert len(names(w, "done")) == len(names(w, "bad")) == 1 and w.events()[-1]["what"] == "drop-file-refused", (
            "the late one is logged"
        )


def test_a_github_failure_leaves_the_verdict_for_the_next_tick():
    with World() as w:
        item, other = w.put(STATE.RETHINK), w.put(STATE.RETHINK)
        rethink(w, "shape", item)
        rethink(w, "drop", other)
        real = w.core.rest

        def down(method, path, body=None, **kw):
            if method == "PATCH" and "body" in body:
                raise GHError(502, "down")
            return real(method, path, body, **kw)

        w.core.rest = down
        try:
            what, _ = tick(w).failed[0]
        finally:
            w.core.rest = real
        assert what == "rethink.on_tick" and w.status(item) == STATE.RETHINK and len(names(w)) == 1
        assert w.status(other) == STATE.DROPPED, "one file does not stop the others"
        assert not tick(w).failed and w.status(item) == STATE.SHAPING and len(comments(w, item)) == 1


def test_a_kill_after_any_write_applies_a_verdict_once():
    """On the real field client: the process dies after its 1st, 2nd, ... write to GitHub (no undo either), then ticks again."""
    for verdict, state in (("shape", STATE.SHAPING), ("drop", STATE.DROPPED)):
        stopped, n = True, 0
        while stopped:
            n += 1
            with World() as w:
                client = on_github(w)
                item = f"factory-site.idea.{issues.create(w.core, WORK, 'Lines', 'old text', 'Idea')['number']}"
                client.set_fields(item, {"Status": STATE.RETHINK, "Code status": STATE.RETHINK})
                w.board = lambda _c=client, _i=item: [contracts.BoardItem(_i, _c.get_fields(_i))]
                said = rethink(w, verdict, item)
                left, send = [n], w.core._send

                def dying(*args, _left=left, _send=send, mutation=False, **kw):
                    if not mutation:
                        return _send(*args, mutation=mutation, **kw)
                    _left[0] -= 1
                    if _left[0] >= 0:
                        done = _send(*args, mutation=mutation, **kw)
                        if _left[0] > 0:
                            return done
                    raise KeyboardInterrupt  # GitHub has the last one, its answer is lost

                w.core._send = dying
                try:
                    tick(w)
                    stopped = False
                except KeyboardInterrupt:
                    pass
                w.core._send = send
                assert not tick(w).failed, (verdict, n)
                got = client.get_fields(item)
                ours = [c for c in comments(w, item) if "Rethought" in c]  # killed inside set_status, the moves stage comments too
                assert got["Status"] == got["Code status"] == state and len(ours) == 1, (verdict, n, got)
                assert issue(w, item)["body"] == (said["body"] if verdict == "shape" else "old text"), (verdict, n)
                assert issue(w, item)["state"] == ("open" if verdict == "shape" else "closed"), (verdict, n)
                assert names(w) == names(w, "bad") == [] and len(names(w, "done")) == 1, (verdict, n)
                assert all(e["who"] == "code" and e["what"] != "close" for e in w.events()), (verdict, n, w.events())
        assert n > 4, "the writes were not counted"


# ---- the skill files ----


def test_the_examples_in_the_skills_are_what_the_commands_take():
    for skill in SKILLS:
        for text in blocks(skill, "json"):
            data = json.loads(text)
            if data.get("dump"):
                data["dump"]["text"] = "said"
            assert contracts.validate("drop-file", data)["kind"] == {"braindump": "ideas", "rethink": "rethink"}[skill]
        head = (ROOT / "skills" / skill / "SKILL.md").read_text().split("---")[1]
        assert f"name: {skill}\n" in head and "disable-model-invocation: true" in head, "only the owner starts it"
        for command in blocks(skill, "bash"):
            program, name, *args = shlex.split(command)
            assert program == "factory" and name in ("drop", "idea"), command
            if name == "idea":
                assert idea_cmd._parser().parse_args(args).action in ("search", "show"), command
                assert f"Bash(factory idea {args[0]} *)" in head, command
        assert "factory drop" not in head, "handing over is confirmed by the owner: --text can name any file"
        assert f"./skills/{skill}" in json.loads((ROOT / ".claude-plugin/plugin.json").read_text())["skills"]


if __name__ == "__main__":
    bad = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok   {name}")
            except Exception as e:  # noqa: BLE001
                bad = 1
                print(f"FAIL {name}: {type(e).__name__}: {e} {getattr(e, '__notes__', '')}")
    sys.exit(bad)
