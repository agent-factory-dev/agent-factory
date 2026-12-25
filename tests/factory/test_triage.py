"""Triage: rules, stage and dry run, with a stub model. Run: `tests/run-all.sh --noclaude v1_triage` (tests/test_v1_triage.sh)."""

import contextlib
import io
import json
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from control import cli, contracts, events, pipeline
from control.contracts import (  # fmt: skip
    CONFIDENCE,
    CONFIDENCES,
    IMPACT,
    LIMIT,
    SIZE,
    SIZES,
    SOURCE,
    SOURCE_FIELD,
    STATE,
    TARGET_REPO,
    VALUE,
    WORKER,
)
from delivery import runner
from github import issues
from ideas import filing, triage
from tests.factory.stubs import TARGET, WORK, World, answer, failure

STAGE = {k: v for k, v in pipeline.discover().items() if k in ("moves", "triage")}
CMD = cli.discover()["triage"]
SAMPLE = ROOT / "tests" / "factory" / "fixtures" / "triage" / "sample.jsonl"
CHORES = f"Chores: {TARGET}"
SHAPE = {"impact": 3, "confidence": "medium", "size": "S"}  # Value 2.4
BACKLOG = {"impact": 2, "confidence": "high", "size": "M"}  # 1
PARK = {"impact": 1, "confidence": "high", "size": "L"}  # 0.25
NITPICK = {"impact": 1, "confidence": "low", "size": "S"}  # 0.5
AGENT = {SOURCE_FIELD: SOURCE.AGENT_IN_WORK}  # without it: the owner's


def says(scores, **judged):
    """The model's answer: these scores, and a judgement per issue number (`_3="duplicate"`)."""
    matches = [{"number": int(n[1:]), "judgement": j, "why": "because"} for n, j in judged.items()]
    return answer("triager", matches=matches, **scores)


def number(item):
    return contracts.key(item)[1]


def issue(w, item):
    return w.server.issues[(WORK, number(item))]


def comments(w, item):
    """What was said on the issue, without the claim comments."""
    return [c["body"] for c in issues.comments(w.core, WORK, number(item)) if "factory:claim" not in c["body"]]


def notes(w, item):
    return [n for _, n in contracts.notes(w.ctx(), item, "scores")]


def ticks(w, n=1):
    for _ in range(n):
        r = w.tick(STAGE)
        assert r.failed == [], r.failed


def triaged(w, *results, ticks_=1, **put):
    """A new Inbox item, and the stage run on it with these model answers."""
    item = w.put(STATE.INBOX, **put)
    w.runner.script("triager", *results)
    ticks(w, ticks_)
    return item


def chores(w):
    return [i for i in w.gh.items if issue(w, i)["title"] == CHORES]


# ---- routes ----


def test_value_routes():
    for scores, state, value in ((SHAPE, STATE.SHAPING, 2.4), (BACKLOG, STATE.BACKLOG, 1), (PARK, STATE.PARKED, 0.25)):
        with World() as w:
            item = triaged(w, says(scores), **{TARGET_REPO: TARGET})
            got = w.fields(item)
            assert (w.status(item), got[VALUE]) == (state, value), got
            assert (got[IMPACT], got[CONFIDENCE], got[SIZE]) == tuple(scores.values()) and not got.get(WORKER)
            assert notes(w, item) == [{**scores, "duplicates": []}] and "Saves time" in comments(w, item)[0]
            assert issue(w, item)["state"] == "open" and w.claim(item)["outcome"] == "triaged"
            e = w.events()[-1]
            assert (e["from"], e["to"], e["tokens"]) == (STATE.INBOX, state, 100) and f"Value {value}" in e["why"], e
            ticks(w, 2)  # nothing changed, so nothing moves
            assert w.status(item) == state and len(w.runner.started) == 1


def test_duplicate_is_merged_and_the_survivor_gains_confidence():
    with World() as w:
        old = triaged(w, says(BACKLOG | {"confidence": "low", "impact": 3}), title="No timeout")  # 0.75: Backlog
        assert w.status(old) == STATE.BACKLOG
        new = triaged(w, says(SHAPE, _1="duplicate"), title="Requests have no timeout", **AGENT)
        assert w.status(new) == STATE.MERGED and issue(w, new)["state_reason"] == "duplicate"
        assert comments(w, new) == ["Duplicate of #1. This one is closed: follow #1 instead."] and VALUE not in w.fields(new)
        assert w.fields(old)[CONFIDENCE] == "medium" and notes(w, old)[-1]["duplicates"] == [2]
        ticks(w)
        assert w.fields(old)[VALUE] == 1.2 and w.status(old) == STATE.BACKLOG
        third = triaged(w, says(SHAPE, _1="duplicate"), title="A timeout is missing", ticks_=2, **AGENT)
        assert w.status(third) == STATE.MERGED
        assert (w.fields(old)[CONFIDENCE], w.fields(old)[VALUE], w.status(old)) == ("high", 1.5, STATE.SHAPING)


def test_copies_that_arrive_together_keep_the_older_one():
    with World() as w:
        old, new = w.put(STATE.INBOX, **AGENT), w.put(STATE.INBOX, **AGENT)
        w.runner.script("triager", says(SHAPE, _1="duplicate"), says(SHAPE, _2="duplicate"))
        STAGE["triage"].run(w.ctx(), new)  # the newer one is done first
        assert w.status(new) == STATE.MERGED and w.status(old) == STATE.INBOX
        ticks(w)  # and the older one cannot go into the newer one
        assert w.status(old) == STATE.BACKLOG and w.fields(old)[CONFIDENCE] == "high"  # medium, and one step for the duplicate


def test_a_duplicate_of_a_merged_item_goes_to_its_survivor():
    with World() as w:
        first = triaged(w, says(BACKLOG | {"confidence": "low"}))
        w.runner.hold = True
        second, third = w.put(STATE.INBOX, **AGENT), w.put(STATE.INBOX, **AGENT)
        w.runner.script("triager", says(SHAPE, _1="duplicate"), says(SHAPE, _2="duplicate"))
        ticks(w)  # both sessions start, so the third is shown the second before that one is merged
        w.runner.hold = False
        ticks(w)
        assert [w.status(i) for i in (second, third)] == [STATE.MERGED] * 2
        assert comments(w, third) == ["Duplicate of #2, which is covered by #1. This one is closed: follow #1 instead."] and notes(
            w, first
        )[-1]["duplicates"] == [2, 3]


def test_the_first_list_of_shown_items_is_kept():
    with World() as w:
        w.runner.hold = True
        old, item = w.put(STATE.READY), w.put(STATE.INBOX, **AGENT)
        w.runner.script("triager", says(SHAPE, _1="duplicate"))
        ticks(w)
        contracts.update_claim(w.ctx(), item, session=None)  # killed before the claim named the session
        issue(w, old)["title"], issue(w, old)["body"] = "x", "x"  # not like it any more
        w.runner.hold = False
        ticks(w)
        assert w.status(item) == STATE.MERGED and len(w.runner.started) == 1


def test_related_gets_a_link_and_goes_on():
    with World() as w:
        w.put(STATE.READY, title="Check anchors")
        w.put(STATE.DONE, title="Report the line")
        item = triaged(w, says(SHAPE, _1="related", _2="duplicate"))  # done before and back again: not a duplicate
        assert w.status(item) == STATE.SHAPING and comments(w, item)[0].startswith("Related: #1, #2. They look like")


def test_a_dropped_item_takes_in_agents_but_not_the_owner():
    with World() as w:
        dropped = w.put(STATE.DROPPED)
        agent = triaged(w, says(SHAPE, _1="duplicate"), **AGENT)
        owner = triaged(w, says(SHAPE, _1="duplicate"))
        assert (w.status(agent), w.status(owner)) == (STATE.MERGED, STATE.SHAPING) and w.fields(dropped)[CONFIDENCE] == "medium"


def test_an_owners_idea_is_never_merged_as_a_duplicate():
    with World() as w:
        old = triaged(w, says(BACKLOG))
        for scores, state in ((SHAPE, STATE.SHAPING), (PARK, STATE.PARKED)):
            item = triaged(w, says(scores, _1="duplicate"))
            assert (
                w.status(item) == state
                and issue(w, item)["state"] == "open"
                and comments(w, item)[0].startswith("Related: #1. They look like")
            )
        ticks(w)
        assert w.fields(old)[CONFIDENCE] == "high" and notes(w, old)[-1]["duplicates"] == [] and w.status(old) == STATE.BACKLOG


def test_an_agents_idea_waits_in_backlog_until_a_person_moves_it():
    for source in (SOURCE.AGENT_IN_WORK, SOURCE.RESEARCH_FACTORY):
        with World() as w:
            item = triaged(w, says(SHAPE), **{SOURCE_FIELD: source})
            assert (w.status(item), w.fields(item)[VALUE]) == (STATE.BACKLOG, 2.4)
            assert "a person moves it to Shaping" in w.events()[-1]["why"]
            w.ctx().write_fields(item, {IMPACT: 5})  # rescored: 4
            ticks(w, 3)
            assert (w.status(item), w.fields(item)[VALUE]) == (STATE.BACKLOG, 4)
            w.drag(item, STATE.PARKED)
            w.ctx().write_fields(item, {IMPACT: 4})  # 3.2, from Parked
            ticks(w, 3)
            assert (w.status(item), w.fields(item)[VALUE]) == (STATE.BACKLOG, 3.2)
            triaged(w, says(SHAPE, _1="duplicate"), ticks_=3, **{SOURCE_FIELD: source})  # one more agent wants it
            assert (w.status(item), w.fields(item)[VALUE]) == (STATE.BACKLOG, 4)
            w.drag(item, STATE.SHAPING)
            w.ctx().write_fields(item, {IMPACT: 3})
            ticks(w, 2)
            assert (w.status(item), w.fields(item)[VALUE]) == (STATE.SHAPING, 3)


def test_nitpicks_fold_into_one_chores_ticket():
    with World() as w:
        near = {TARGET_REPO: TARGET, **AGENT}
        first = triaged(w, says(NITPICK), title="Typo in README", ticks_=2, **near)
        [ticket] = chores(w)
        assert w.status(first) == STATE.MERGED and issue(w, first)["state_reason"] == "duplicate"
        assert comments(w, first)[-1] == (
            f"Folded into #{number(ticket)}, a list of small jobs for {TARGET}. This one is closed: follow #{number(ticket)} instead."
        )
        assert w.filed[0][0]["target_repo"] == TARGET and w.filed[0][1:] == (SOURCE.AGENT_IN_WORK, None)
        assert (w.status(ticket), w.fields(ticket)[VALUE]) == (STATE.PARKED, 0.5) and len(w.runner.started) == 1  # no model for it
        second = triaged(w, says(NITPICK), title="Trailing spaces", ticks_=3, **near)
        lines = triage.chores_lines(issue(w, ticket)["body"])
        assert lines == {number(first): 0.5, number(second): 0.5} and len(chores(w)) == 1
        assert (w.status(ticket), w.fields(ticket)[VALUE]) == (STATE.BACKLOG, 1)
        again = triaged(w, says(NITPICK, **{f"_{number(first)}": "duplicate"}), title="README typo", ticks_=2, **near)
        assert w.status(again) == STATE.MERGED and len(triage.chores_lines(issue(w, ticket)["body"])) == 2  # no line twice
        assert comments(w, again) == [
            f"Duplicate of #{number(first)}, which is covered by #{number(ticket)}. This one is closed: follow #{number(ticket)} instead."
        ]
        triaged(w, says(NITPICK), title="Blank lines", ticks_=3, **near)
        assert (w.status(ticket), w.fields(ticket)[VALUE]) == (STATE.BACKLOG, 1.5)  # agents' own, so it waits for a person
        w.drag(ticket, STATE.SHAPING)
        triaged(w, says(NITPICK), title="Full stop", ticks_=2, **near)  # the person did not pick this one: a new ticket
        assert len(chores(w)) == 2 and w.fields(ticket)[VALUE] == 1.5 and w.status(ticket) == STATE.SHAPING


def test_the_owners_nitpicks_go_into_a_ticket_of_their_own():
    with World() as w:
        triaged(w, says(NITPICK), title="Typo", ticks_=2, **{TARGET_REPO: TARGET, **AGENT})
        for title in ("Trailing spaces", "Blank lines", "Full stop"):
            triaged(w, says(NITPICK), title=title, ticks_=3, **{TARGET_REPO: TARGET})
        agents, owners = chores(w)
        assert (w.status(agents), w.fields(agents)[VALUE]) == (STATE.PARKED, 0.5)
        assert (w.status(owners), w.fields(owners)[VALUE]) == (STATE.SHAPING, 1.5)
        triaged(w, says(NITPICK), title="Two dates", ticks_=2, **{TARGET_REPO: TARGET})  # waiting to be shaped: still the same ticket
        assert w.fields(owners)[VALUE] == 2 and w.status(owners) == STATE.SHAPING
        contracts.take_claim(w.ctx(), owners, "shaping")
        triaged(w, says(NITPICK), title="Old link", ticks_=2, **{TARGET_REPO: TARGET})  # being shaped: a new one
        assert len(chores(w)) == 3 and w.fields(owners)[VALUE] == 2


def test_a_chores_ticket_cut_short_is_finished_by_its_own_nitpick():
    with World() as w:
        agents, owners = w.put(STATE.INBOX, title="Typo", **{TARGET_REPO: TARGET, **AGENT}), w.put(STATE.INBOX, **{TARGET_REPO: TARGET})
        line = triage.chores_line(item(number(agents), "Typo"), 0.5)
        half = issues.create(w.core, WORK, CHORES, line, "Idea")["number"]  # killed before it got a Source and a Status
        w.gh.items[f"factory-site.idea.{half}"] = {}
        w.runner.script("triager", says(NITPICK), says(NITPICK))
        for i in (owners, agents):  # the owner's is done first
            STAGE["triage"].run(w.ctx(), i)
        found = {w.fields(i)[SOURCE_FIELD]: triage.chores_lines(issue(w, i)["body"]) for i in chores(w)}
        assert found == {SOURCE.YOU: {number(owners): 0.5}, SOURCE.AGENT_IN_WORK: {number(agents): 0.5}}, found


def test_a_repeated_nitpick_of_the_owner_is_linked_and_adds_no_line():
    with World() as w:
        first = triaged(w, says(NITPICK), title="Typo in README", ticks_=2, **{TARGET_REPO: TARGET})
        [ticket] = chores(w)
        for _ in range(2):
            again = triaged(w, says(NITPICK, _1="duplicate"), title="README typo", ticks_=2, **{TARGET_REPO: TARGET})
            assert (
                w.status(again) == STATE.PARKED
                and issue(w, again)["state"] == "open"
                and comments(w, again)[0].startswith("Related: #1. They look like")
            )
        assert triage.chores_lines(issue(w, ticket)["body"]) == {number(first): 0.5}
        assert (w.status(ticket), w.fields(ticket)[VALUE]) == (STATE.PARKED, 0.5) and len(chores(w)) == 1


def test_nitpicks_without_a_source_share_the_owners_ticket():
    with World() as w:
        for title in ("Typo", "Blank lines"):
            triaged(w, says(NITPICK), title=title, ticks_=2, **{TARGET_REPO: TARGET, SOURCE_FIELD: None})
        [ticket] = chores(w)
        assert w.fields(ticket)[SOURCE_FIELD] == SOURCE.YOU and len(triage.chores_lines(issue(w, ticket)["body"])) == 2


def test_a_nitpick_of_no_known_repo_is_routed_by_value():
    for repo in ({}, {TARGET_REPO: "no such repo"}):
        with World() as w:
            assert w.status(triaged(w, says(NITPICK), **repo)) == STATE.PARKED and not chores(w)


def test_an_idea_that_is_only_called_chores_is_triaged_like_any_other():
    with World() as w:
        idea = triaged(w, says(BACKLOG), title=CHORES)
        assert w.status(idea) == STATE.BACKLOG and len(w.runner.started) == 1
        triaged(w, says(NITPICK), title="Typo", ticks_=2, **{TARGET_REPO: TARGET})
        assert len(chores(w)) == 2 and "(#" not in issue(w, idea)["body"]  # the line went into a ticket of its own


def test_comment_marks_in_titles_hide_no_line():
    with World() as w:
        for title in ("Close the <!-- mark", "Drop the --> mark"):
            triaged(w, says(NITPICK), title=title, ticks_=3, **{TARGET_REPO: TARGET})
        [ticket] = chores(w)
        assert (w.status(ticket), w.fields(ticket)[VALUE]) == (STATE.BACKLOG, 1)


def test_an_issue_closed_by_hand_takes_nothing_in():
    with World() as w:
        old = w.put(STATE.READY)
        issues.close(w.core, WORK, number(old), "completed")  # its Status is still Ready
        item = w.put(STATE.INBOX, **AGENT)
        w.runner.script("triager", says(SHAPE, _1="duplicate"))
        STAGE["triage"].run(w.ctx(), item)
        assert w.status(item) == STATE.BACKLOG and comments(w, item)[0].startswith("Related: #1. They look like")


def test_a_match_the_model_was_not_shown_is_ignored():
    with World() as w:
        olds = [w.put(STATE.DONE) for _ in range(w.cfg["triage"]["near_count"])]
        unshown = w.put(STATE.BACKLOG, **{VALUE: 2.4})  # just as like it, but one too many
        new = w.put(STATE.INBOX, **AGENT)
        w.runner.script("triager", says(SHAPE, _1="related", **{f"_{number(unshown)}": "duplicate", "_99": "related"}))
        STAGE["triage"].run(w.ctx(), new)
        assert number(unshown) == len(olds) + 1 and len(w.runner.started) == 1
        assert w.status(new) == STATE.BACKLOG and comments(w, new)[0].startswith("Related: #1. They look like")


def test_owner_scores_are_never_overwritten():
    with World() as w:
        item = triaged(w, says(SHAPE), says(SHAPE, _1="duplicate"), **{IMPACT: 1, CONFIDENCE: "low"})
        assert notes(w, item) == [{"impact": None, "confidence": None, "size": "S", "duplicates": []}]
        got = w.fields(item)
        assert (got[IMPACT], got[CONFIDENCE], got[SIZE], got[VALUE]) == (1, "low", "S", 0.5)
        assert w.status(triaged(w, **AGENT)) == STATE.MERGED
        assert w.fields(item)[CONFIDENCE] == "low"
    with World() as w:  # set by the owner after triage
        item = triaged(w, says(BACKLOG | {"confidence": "low"}))
        w.ctx().write_fields(item, {CONFIDENCE: "medium"})
        assert w.status(triaged(w, says(SHAPE, _1="duplicate"), **AGENT)) == STATE.MERGED
        assert w.fields(item)[CONFIDENCE] == "medium"


def test_a_score_set_while_the_session_runs_wins():
    with World() as w:
        w.runner.hold = True
        item = triaged(w, says(SHAPE))
        w.ctx().write_fields(item, {IMPACT: 5})
        w.runner.hold = False
        ticks(w)
        assert w.fields(item)[IMPACT] == 5 and w.fields(item)[VALUE] == 4


# ---- no usable answer ----


def test_bad_answer_is_retried_once_then_stays_in_inbox_with_an_event():
    bad = runner.SessionResult(ok=True, result={"impact": 9}, usage={"tokens": 7})
    with World() as w:
        item = triaged(w, bad, says(SHAPE), ticks_=2)
        assert w.status(item) == STATE.SHAPING and len({d for _, d in w.runner.started}) == 2
    with World() as w:
        item = triaged(w, bad, bad, says(SHAPE), ticks_=5)
        assert w.status(item) == STATE.INBOX and len(w.runner.started) == 2 and not w.gh.items[item].get(WORKER)
        assert [(e["what"], e["tokens"]) for e in w.events()] == [("triage-retry", 7), ("triage-failed", 7)]
        assert "impact" in w.events()[-1]["why"] and w.claim(item)["outcome"]
        w.advance(86400)
        ticks(w)
        assert len(w.runner.started) == 2 and len(w.events()) == 2
        w.drag(item, STATE.BACKLOG)  # a person can still route it
        ticks(w)
        assert w.status(item) == STATE.BACKLOG


def test_a_usage_limit_waits_and_uses_no_try():
    with World() as w:
        reset = contracts.iso(contracts.utcnow() + contracts.timedelta(hours=2))
        item, other = triaged(w, failure("usage-limit", reset)), w.put(STATE.INBOX)
        ticks(w, 2)
        assert w.status(item) == w.status(other) == STATE.INBOX and len(w.runner.started) == 1  # nothing starts before the reset
        w.advance(7300)
        w.runner.script("triager", says(SHAPE), says(SHAPE))
        ticks(w)
        assert w.status(item) == w.status(other) == STATE.SHAPING


def test_a_duplicate_closed_before_a_kill_still_names_the_other_one():
    now, old = "Duplicate of #2, which is covered by #1. This one is closed: follow #1 instead.", "Duplicate of #2, which went into #1."
    for text in (now, old, "Duplicate of #1.", "Folded into #1, the Chores: lab/linkcheck ticket."):
        with World() as w:
            item = w.put(STATE.INBOX)
            issues.comment(w.core, WORK, number(item), text)
            issues.close(w.core, WORK, number(item), "duplicate")
            ticks(w)
            assert w.status(item) == STATE.MERGED and w.events()[-1]["why"] == "merged into #1", text


def test_somebody_elses_duplicate_comment_on_a_closed_idea_is_not_the_factorys():
    with World() as w:
        w.put(STATE.DONE)
        item = w.put(STATE.INBOX)
        w.post(item, "Duplicate of #1.")
        issues.close(w.core, WORK, number(item), "duplicate")
        ticks(w)
        assert w.status(item) == STATE.MERGED and w.events()[-1]["why"] == "a person closed it as duplicate"


def test_somebody_elses_comment_does_not_move_where_duplicates_go():
    with World() as w:
        triaged(w, says(BACKLOG | {"confidence": "low"}))
        w.runner.hold = True
        second, third = w.put(STATE.INBOX, **AGENT), w.put(STATE.INBOX, **AGENT)
        w.put(STATE.BACKLOG)  # #4
        w.runner.script("triager", says(SHAPE, _1="duplicate"), says(SHAPE, _2="duplicate"))
        ticks(w)  # both sessions start, so the third is shown the second before that one is merged
        w.runner.hold = False
        STAGE["triage"].run(w.ctx(), second)
        w.post(second, "Duplicate of #4.")
        STAGE["triage"].run(w.ctx(), third)
        assert comments(w, third) == ["Duplicate of #2, which is covered by #1. This one is closed: follow #1 instead."]


def test_the_factory_writes_its_mark_though_somebody_else_wrote_the_same_words():
    text = "Duplicate of #1. This one is closed: follow #1 instead."
    with World() as w:
        triaged(w, says(BACKLOG | {"confidence": "low"}))
        item = w.put(STATE.INBOX, **AGENT)
        w.post(item, text)
        w.runner.script("triager", says(SHAPE, _1="duplicate"))
        ticks(w)
        assert [c["body"] for c in contracts.own_comments(w.ctx(), item) if c["body"] == text] == [text]


def test_a_config_without_the_triage_group_fails_loudly():
    with World(triage=None) as w:
        item = w.put(STATE.INBOX)
        [(what, e)] = w.tick(STAGE).failed
        assert item in what and "triage" in str(e) and w.status(item) == STATE.INBOX


def test_an_answer_that_comes_while_refinement_is_off_waits():
    with World() as w:
        w.runner.hold = True
        item = triaged(w, says(SHAPE))
        w.runner.hold, w.cfg["refinement"] = False, "off"
        ticks(w, 2)
        assert w.status(item) == STATE.INBOX and IMPACT not in w.fields(item)
        w.cfg["refinement"] = None  # not in the config: on
        ticks(w)
        assert w.status(item) == STATE.SHAPING and len(w.runner.started) == 1


def test_only_so_many_sessions_at_once():
    with World() as w:
        w.runner.hold = True
        items = [w.put(STATE.INBOX) for _ in range(5)]
        ticks(w, 2)
        assert len(w.runner.started) == w.cfg["triage"]["at_once"] == 3
        w.runner.hold = False
        ticks(w, 2)
        assert all(w.status(i) != STATE.INBOX for i in items)


# ---- people ----


def test_a_person_moves_or_closes_it_while_the_session_runs():
    for close in (False, True):
        with World() as w:
            w.runner.hold = True
            item = triaged(w)
            if close:
                issues.close(w.core, WORK, number(item), "duplicate")
            else:
                w.drag(item, STATE.PARKED)
            ticks(w)
            assert w.status(item) == (STATE.MERGED if close else STATE.PARKED)
            assert w.runner.stopped and w.claim(item)["outcome"] and not w.gh.items[item].get(WORKER)


def test_only_a_changed_value_moves_an_item():
    with World() as w:
        item = triaged(w, says(PARK))
        w.drag(item, STATE.BACKLOG)  # the owner wants it after all
        ticks(w, 2)
        assert w.status(item) == STATE.BACKLOG  # though its Value is below the park bar
        w.ctx().write_fields(item, {SIZE: "M"})  # 0.5
        ticks(w)
        assert (w.status(item), w.fields(item)[VALUE]) == (STATE.PARKED, 0.5)
        w.ctx().write_fields(item, {IMPACT: 5})  # 2.5
        ticks(w)
        assert w.status(item) == STATE.BACKLOG
        ticks(w)
        assert (w.status(item), w.fields(item)[VALUE]) == (STATE.SHAPING, 2.5)
        assert "was 0.5" in w.events()[-1]["why"]


def test_the_value_in_the_shaping_queue_is_kept_right():
    with World() as w:
        waiting, held = w.put(STATE.SHAPING), w.put(STATE.SHAPING)  # Value 3, though the scores say 2.4
        contracts.take_claim(w.ctx(), held, "shaping")
        ticks(w)
        assert (w.fields(waiting)[VALUE], w.fields(held)[VALUE]) == (2.4, 3)
        w.ctx().write_fields(waiting, {IMPACT: 1})
        ticks(w)
        assert (w.status(waiting), w.fields(waiting)[VALUE]) == (STATE.SHAPING, 0.8)  # only the number changes


def test_an_item_that_moved_in_this_tick_is_seen_where_it_is_now():
    with World() as w:
        parked = w.put(STATE.PARKED, **{IMPACT: 1, VALUE: 0.8})
        w.advance(w.cfg["limits_seconds"][LIMIT.PARKED_ARCHIVE] + 1)
        new, ctx = w.put(STATE.INBOX, **AGENT), w.ctx()
        w.runner.script("triager", says(SHAPE, _1="duplicate"))
        STAGE["triage"].run(ctx, parked)
        STAGE["triage"].run(ctx, new)
        assert (w.status(parked), w.status(new)) == (STATE.DROPPED, STATE.MERGED)
        assert w.fields(parked)[CONFIDENCE] == "medium"  # a dropped one gains nothing


def test_a_card_a_person_parked_before_triage_stays_there():
    with World() as w:
        item = w.put(STATE.INBOX, **{IMPACT: 5, CONFIDENCE: "high", SIZE: "S"})
        w.drag(item, STATE.PARKED)
        ticks(w, 2)
        assert (w.status(item), w.fields(item)[VALUE]) == (STATE.PARKED, 5) and not w.runner.started


def test_parked_and_untouched_is_dropped():
    with World() as w:
        item = triaged(w, says(PARK))
        limit = w.cfg["limits_seconds"][LIMIT.PARKED_ARCHIVE]
        w.advance(limit - 3600)
        touched = w.ctx().now().strftime("%Y-%m-%dT%H:%M:%SZ")
        w.advance(7200)
        issue(w, item)["updated_at"] = touched  # somebody commented an hour before the limit
        ticks(w)
        assert w.status(item) == STATE.PARKED
        w.advance(limit)
        ticks(w)
        assert w.status(item) == STATE.DROPPED and issue(w, item)["state_reason"] == "not_planned"


# ---- a kill at any write ----


def kill_everywhere(setup, check):
    """Run the stage on setup(w)'s item, killed before its 1st, 2nd, ... write to GitHub; then ticks as after a restart, and check."""
    for n in range(1, 40):
        with World() as w:
            item, left = setup(w), [n]
            send, write = w.core._send, w.gh.set_fields

            def count(left=left):
                left[0] -= 1
                if left[0] == 0:
                    raise KeyboardInterrupt

            def rest(method, path, *a, send=send, count=count, **k):
                if method != "GET":
                    count()
                return send(method, path, *a, **k)

            def fields(*a, write=write, count=count):
                count()
                return write(*a)

            w.core._send, w.gh.set_fields = rest, fields
            try:
                STAGE["triage"].run(w.ctx(), item)
                finished = True
            except KeyboardInterrupt:
                finished = False
            w.core._send, w.gh.set_fields = send, write
            ticks(w, 4)
            check(w, item, n)
            if finished:
                assert n > 5, n
                return
    raise AssertionError("never finished")


def test_a_kill_at_any_write_is_put_right():
    def scored(w):
        w.runner.script("triager", says(SHAPE))
        return w.put(STATE.INBOX)

    def is_scored(w, item, n):
        got = w.fields(item)
        assert (w.status(item), got[IMPACT], got[CONFIDENCE], got[VALUE]) == (STATE.SHAPING, 3, "medium", 2.4), (n, got)
        assert len(notes(w, item)) == 1 and len(w.runner.started) == 1 and not got.get(WORKER), n

    kill_everywhere(scored, is_scored)

    def duplicate(w):
        triaged(w, says(BACKLOG | {"confidence": "low"}))
        w.runner.script("triager", says(SHAPE, _1="duplicate"))
        return w.put(STATE.INBOX, **AGENT)

    def is_merged(w, item, n):
        old = "factory-site.idea.1"
        assert w.status(item) == STATE.MERGED and issue(w, item)["state_reason"] == "duplicate", n
        assert w.fields(old)[CONFIDENCE] == "medium" and notes(w, old)[-1]["duplicates"] == [2], n  # one step, once
        assert comments(w, item) == ["Duplicate of #1. This one is closed: follow #1 instead."], n

    kill_everywhere(duplicate, is_merged)

    def nitpick(w):
        w.file_idea = filing._file_idea  # the real one, which takes several writes
        w.runner.script("triager", says(NITPICK))
        return w.put(STATE.INBOX, **{TARGET_REPO: TARGET})

    def is_folded(w, item, n):
        [ticket] = chores(w)
        assert w.status(item) == STATE.MERGED and triage.chores_lines(issue(w, ticket)["body"]) == {1: 0.5}, n
        assert (w.status(ticket), w.fields(ticket)[VALUE]) == (STATE.PARKED, 0.5), n
        assert issue(w, ticket)["body"].count("(#1, ") == 1, n

    kill_everywhere(nitpick, is_folded)


# ---- the rules ----


def item(n, title, text="", **k):
    return triage.Item(n, title, text, status=k.pop("status", STATE.BACKLOG), **k)


def test_near_items():
    with World() as w:
        now = contracts.utcnow()
        old = contracts.iso(now - contracts.timedelta(days=91))
        found = [
            item(1, "[audit] No timeout on HTTP requests"),
            item(2, "Dark mode for the site"),
            item(3, "HTTP requests without timeout", status=STATE.DROPPED, closed=old),
            item(4, "HTTP requests without timeout", status=STATE.MERGED),
            item(5, CHORES, "- [ ] HTTP request timeout (#6, Value 0.5)\n- [x] done (#7, Value 0.5)"),
            item(6, "HTTP request timeout", status=STATE.MERGED),
            item(9, "HTTP requests have no timeout"),
        ]
        near = triage.near(w.cfg, item(8, "[bot] HTTP requests have no timeout"), {i.number: i for i in found}, now)
        assert [i.number for i in near] == [1, 6], near
        assert len(triage.near(w.cfg, item(99, "x y z"), {n: item(n, "x y z") for n in range(20)}, now)) == w.cfg["triage"]["near_count"]


def test_the_brief_names_every_score_and_the_texts_are_data():
    brief = triage.BRIEF.read_text()
    for name in (*CONFIDENCES, *SIZES, "duplicate", "related", "distinct", *map(str, range(1, 6))):
        assert re.search(rf"^\| {name} \|", brief, re.MULTILINE), name
    example = json.loads(brief.rstrip().splitlines()[-1])
    assert contracts.validate("triage-result", example) == example
    asked = triage.prompt(item(2, 'A "quoted" title', "text\n}"), [item(1, "Old")])
    data = json.loads(asked.removeprefix(brief))
    assert (data["new"]["title"], data["existing"][0]["number"]) == ('A "quoted" title', 1)


def test_only_the_factorys_marks_are_left_out_of_a_text():
    idea = {
        "title": "x",
        "what": 'In [x](x.md "<!--") the links after it are lost.\n\n<!-- [a](a.md) -->',
        "why": "They are never checked.",
    }
    body = filing._idea_text(idea, filing._mark("ideas-1", 0))[1] + "\r\n<!-- shaped -->"  # as an Idea of a drop file is filed
    seen = json.loads(triage.prompt(item(7, "x", body), []).removeprefix(triage.BRIEF.read_text()))["new"]["text"]
    assert seen == f"### What\n\n{idea['what']}\n\n### Why\n\n{idea['why']}", seen


def test_chores_lines():
    body = "### What\r\n\r\n- [ ] Typo (in README) (#3, Value 0.5)\r\n- [x] Old (#4, Value 0.5)\r\n\r\n### Why\r\n\r\nSmall."
    line = triage.chores_line(item(5, "Two\nlines"), 0.25)
    more = triage.add_line(body, line)
    assert triage.chores_lines(more) == {3: 0.5, 5: 0.25} and triage.chores_value(more) == 0.75 and more.endswith("Small.")
    assert more.index("#4") < more.index("#5") < more.index("### Why")
    hidden = triage.chores_line(item(6, "The <!-- mark is not closed"), 0.5)
    assert triage.chores_lines(triage.add_line(more, hidden)) == {3: 0.5, 5: 0.25, 6: 0.5}
    assert triage.has_line(more, 4) and not triage.has_line(more, 44) and triage.chores_lines(triage.add_line("", line)) == {5: 0.25}


# ---- the dry run ----


def stub(cfg, question):
    """A model that answers by simple rules, so the sample always gives the same counts."""
    data = json.loads(question.removeprefix(triage.BRIEF.read_text()))
    new, words = data["new"], lambda i: set(re.findall(r"[a-z]{4,}", (i["title"] + i["text"]).lower())) - {"audit", "what"}
    same = [i for i in data["existing"] if i["repo"] == new["repo"] and len(words(i) & words(new)) >= 5]
    small = re.search(r"cosmetic|spelling|consistency|dead code|readability|tidiness", new["text"], re.IGNORECASE)
    big = re.search(r"rewrite|new framework|web page|machine learning|dark mode", new["title"], re.IGNORECASE)
    size, impact = ("S", 1) if small else ("L", 2) if big else ("M", 3)
    judge = lambda i: "duplicate" if i in same else "related"
    matches = [{"number": i["number"], "judgement": judge(i), "why": "words"} for i in data["existing"]]
    return {"matches": matches, "impact": impact, "confidence": "low" if small else "medium", "size": size, "why": "rules"}


def test_dry_run_routes_the_sample_and_writes_nothing():
    with World() as w:
        new, out = CMD.read(SAMPLE), io.StringIO()
        assert len(new) >= 50 and sum(i.title.startswith("[audit]") for i in new) >= 20
        counts = CMD.dry_run(w.cfg, new, stub, out)
        routes = {k: v for k, v in counts.items() if k != "with a Related link"}
        assert sum(routes.values()) == len(new) == len(out.getvalue().splitlines()), counts
        for route in ("Merged (duplicate)", "Merged (nitpick)", STATE.BACKLOG, STATE.PARKED):
            assert routes.get(route), (route, counts)
        assert not events.path().exists() and w.server.requests[len(w.server.issue_fields["lab"]) :] == [] and w.gh.writes == []


def test_only_the_owners_scores_in_a_file_count():
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "ideas.jsonl"
        idea = {"title": "x", "what": "y", "why": "z", "scores": {"impact": 5, "confidence": None, "size": "S"}}
        path.write_text("".join(json.dumps(idea | s) + "\n" for s in ({"source": SOURCE.YOU}, {"source": SOURCE.AGENT_IN_WORK}, {})))
        assert [i.fields for i in CMD.read(path)] == [{IMPACT: 5, SIZE: "S"}, {}, {}]
        assert [i.source for i in CMD.read(path)] == [SOURCE.YOU, SOURCE.AGENT_IN_WORK, None]  # None: as the owner's


def test_dry_run_counts_an_invalid_answer_after_one_retry():
    asked = []

    def broken(cfg, question):
        asked.append(question)
        return {"impact": 9}

    with World() as w:
        assert CMD.dry_run(w.cfg, CMD.read(SAMPLE)[:2], broken, io.StringIO()) == {"stays in Inbox": 2} and len(asked) == 4


def test_the_command_asks_claude_without_tools_or_an_api_key():
    with tempfile.TemporaryDirectory() as d:
        fake, seen = Path(d) / "claude", Path(d) / "seen"
        answer_ = json.dumps({"matches": [], **SHAPE, "why": "ok"})
        reply = json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": f"```json\n{answer_}\n```"})
        fake.write_text(f"#!/bin/sh\ncat > /dev/null\necho \"key=$ANTHROPIC_API_KEY $*\" > '{seen}'\ncat <<'END'\n{reply}\nEND\n")
        fake.chmod(0o755)
        ideas = Path(d) / "ideas.jsonl"
        ideas.write_text(SAMPLE.read_text().splitlines()[0] + "\n")
        count, no_group = Path(d) / "count", Path(d) / "site.yaml"
        silent = Path(d) / "silent"
        silent.write_text(f"#!/bin/sh\ncat > /dev/null\necho x >> '{count}'\n")
        silent.chmod(0o755)
        no_group.write_text(re.sub(r"(?ms)^triage:.*?(?=^\S)", "", CMD.TEMPLATE.read_text()))
        old = {k: os.environ.get(k) for k in ("FACTORY_CLAUDE", "ANTHROPIC_API_KEY")}
        os.environ |= {"FACTORY_CLAUDE": str(fake), "ANTHROPIC_API_KEY": "not-a-key"}
        try:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                assert CMD.run(["--dry-run", "--from-file", str(ideas)]) == 0, err.getvalue()
                os.environ["FACTORY_CLAUDE"] = str(silent)
                assert CMD.run(["--dry-run", "--from-file", str(ideas)]) == 0  # no answer at all: one retry, then the next idea
                assert CMD.run(["--dry-run", "--from-file", str(ideas), "--config", str(no_group)]) == 1
                ideas.write_text("{}\n")
                assert CMD.run(["--dry-run", "--from-file", str(ideas)]) == 1
        finally:
            for k, v in old.items():
                os.environ.pop(k) if v is None else os.environ.update({k: v})
        assert "1 ideas, nothing written" in out.getvalue() and "line 1" in err.getvalue()
        assert "stays in Inbox" in out.getvalue() and count.read_text() == "x\nx\n" and "no `triage` group" in err.getvalue()
        said = seen.read_text()
        assert said.startswith("key= ") and "--tools  " in said and "--safe-mode" in said, said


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
