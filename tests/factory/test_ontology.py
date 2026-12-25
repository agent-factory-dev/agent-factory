"""v1 ontology tests. Run: `uv run --with pytest pytest tests/factory/test_ontology.py`, or `tests/run-all.sh --noclaude v1_ontology`
(tests/test_v1_ontology.sh runs this file as a script and prints one `ok` line per test)."""

import hashlib
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from control import ontology as ont

FIXTURE = ROOT / "tests" / "factory" / "fixtures" / "diagram2-transitions.txt"


def fixture_rows():
    rows = []
    for line in FIXTURE.read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            rows.append(tuple(c.strip() for c in line.split("|")))
    return rows  # (id, from, to, mover)


def raises(exc, fn, *a):
    try:
        fn(*a)
    except exc as e:
        return e
    raise AssertionError(f"{fn.__name__}{a} did not raise {exc.__name__}")


def test_every_topic_loads():
    o = ont.load()
    for topic in ont.TOPICS:
        assert o.data[topic], topic
    assert set(o.jobtypes) == {"Dump", "Idea", "Research", "Fix", "Feature"}
    assert set(o.block_reasons) == {"needs-access", "needs-decision", "keeps-failing", "outside-down"}
    assert set(o.sources) == {"you", "agent-in-work", "research-factory"}
    assert set(o.objects) == {"dump", "idea", "ticket", "job-type", "worker", "run", "pr", "block", "event"}


def test_every_job_type_says_how_many_cases_the_checker_tries():
    data = {t: dict(v) for t, v in ont.load().data.items()}
    jobs = data["jobtypes"]["jobtypes"]
    for bad in ({}, {"checker-cases": "2"}, {"checker-cases": -1}):
        fix = {k: v for k, v in jobs["Fix"].items() if k != "checker-cases"} | bad
        data["jobtypes"] = {**data["jobtypes"], "jobtypes": {**jobs, "Fix": fix}}
        assert "Fix.checker-cases" in str(raises(ont.OntologyError, ont.Ontology, data)), bad


def test_diagram2_rows_all_allowed_and_no_others():
    o = ont.load()
    rows = fixture_rows()
    assert len([r for r in rows if r[0].isdigit()]) == 46  # the table's rows; the extras have a letter (22b)
    want = {(f, t, m) for _, f, t, m in rows}
    got = {(t["from"], t["to"], t["mover"]) for t in o.transitions}
    assert want - got == set(), f"in the diagram, not the ontology: {sorted(want - got)}"
    assert got - want == set(), f"in the ontology, not the diagram: {sorted(got - want)}"
    assert sorted(r[0] for r in rows) == sorted(t["id"] for t in o.transitions)  # same ids
    for _, f, t, m in rows:
        assert o.allowed(f, t, m), (f, t, m)
    # some transitions the table does not have
    for f, t in [("Done", "Ready"), ("Inbox", "Ready"), ("Building", "Done"), ("Dropped", "Inbox"), ("Ready", "Building")]:
        assert not o.allowed(f, t), (f, t)
    assert o.allowed("Blocked", "Ready", "human") and o.allowed("Blocked", "Ready", "code")
    assert not o.allowed("Building", "Ready", "human")


def test_unknown_names_raise_with_the_known_list():
    o = ont.load()
    for fn, bad, known in [
        (o.state, "Nowhere", "Inbox"),
        (o.jobtype, "Chore", "Feature"),
        (o.block_reason, "idea-invalid", "needs-access"),
        (o.source, "stranger", "agent-in-work"),
        (o.object_type, "widget", "ticket"),
    ]:
        e = raises(ont.UnknownName, fn, bad)
        assert bad in str(e) and known in str(e), str(e)
    e = raises(ont.UnknownName, o.allowed, "Inbox", "Nowhere")
    assert "Nowhere" in str(e) and "Ready" in str(e)
    assert isinstance(e, ValueError)


def test_full_name():
    assert ont.full_name("factory-site", "ticket", 12) == "factory-site.ticket.12"
    assert ont.full_name("demo", "pr", "7") == "demo.pr.7"
    raises(ont.UnknownName, ont.full_name, "work", "ticketz", 1)
    raises(ont.OntologyError, ont.full_name, "", "ticket", 1)


def test_timeouts_and_blocks_follow_the_spec():
    o = ont.load()
    by = {(t["state"], t["limit"]): t for t in o.timeouts}
    assert by[("Taken", "taken")]["to"] == "Ready"
    for s in ("Checking", "Sent back", "Merging"):
        assert [t for t in o.timeouts if t["state"] == s and t["to"] == "Blocked" and t["reason"] == "keeps-failing"], s
    assert by[("Building", "building-budget")]["reason"] == "keeps-failing"
    assert by[("CI", "ci")]["reason"] == "outside-down"
    assert by[("Shaping", "shaping")]["to"] == "Rethink"
    assert o.block_reasons["outside-down"]["code-may-clear"] is True
    assert all(r["owner-step"] for r in o.block_reasons.values())


def test_validation_catches_a_bad_reference():
    import shutil

    with tempfile.TemporaryDirectory() as d:
        shutil.copytree(ont.DIR, d, dirs_exist_ok=True)
        f = Path(d) / "timeouts.yaml"
        f.write_text(f.read_text().replace("reason: outside-down", "reason: made-up", 1))
        e = raises(ont.UnknownName, ont.load, d)
        assert "made-up" in str(e) and "outside-down" in str(e)
        f.write_text(f.read_text().replace("reason: made-up", "reason: outside-down"))
        (Path(d) / "sources.yaml").unlink()
        raises(ont.OntologyError, ont.load, d)


def test_yaml_subset_reader():
    got = ont.parse("a:\n  - x: 1\n    y: [p, q]\n  - 'z: w'\nb: \"c # d\"  # note\nc:\n  k: true\n")
    assert got == {"a": [{"x": 1, "y": ["p", "q"]}, "z: w"], "b": "c # d", "c": {"k": True}}, got
    for bad in ("a: 1\na: 2\n", "a: {b: 1}\n", "a:\n\t- b\n"):
        raises(ont.OntologyError, ont.parse, bad)


def test_prototype_ontology_untouched():
    # sha256 of core/ontology.yaml at commit 33bdbea, the prototype's release. Pinned, not read from git: CI clones have no tags or main.
    want = "2cce9ca7b8b0521737fd6ff351446acc11fa830c98b73d2a1a171f1f85eba70b"
    got = hashlib.sha256((ROOT / "core" / "ontology.yaml").read_bytes()).hexdigest()
    assert got == want, f"core/ontology.yaml is not the prototype's (commit 33bdbea): sha256 {got}, want {want}"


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
