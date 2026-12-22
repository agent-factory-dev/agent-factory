"""v1 config tests. Run: `tests/run-all.sh --noclaude v1_config` (tests/test_v1_config.sh runs this file as a script)."""

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from lib.v1.control import config, ontology

TEMPLATE = ROOT / "templates" / "v1" / "site-config.yaml"
LINT = ROOT / "tools" / "lint_hardcoded.py"


def raises(fn, *a, **k):
    try:
        fn(*a, **k)
    except config.ConfigError as e:
        return str(e)
    raise AssertionError("no ConfigError raised")


def edited(old, new, text=None):
    text = text or TEMPLATE.read_text()
    assert old in text, old
    return text.replace(old, new, 1)


def test_template_has_specs_numbers():
    c = config.load(TEMPLATE)
    lim = c["limits_seconds"]
    assert (lim["lease"], c["heartbeat_seconds"], lim["building-budget"], c["max_rounds"]) == (900, 300, 14400, 3)
    assert (lim["checking"], lim["ci"], lim["taken"], c["poll_seconds"]) == (1800, 2700, 600, 300)
    assert (c["shape_bar"], c["park_bar"], lim["parked-archive"], c["workers"], c["paused"]) == (1.5, 0.75, 90 * 86400, 1, False)
    assert set(lim) == {t["limit"] for t in ontology.default().timeouts}


def test_rejects_unknown_key_wrong_type_unknown_name():
    assert "unknown key 'colour'" in raises(config.parse, TEMPLATE.read_text() + "colour: red\n")
    assert "workers" in raises(config.parse, edited("workers: 1", "workers: many"))
    assert "workers" in raises(config.parse, edited("workers: 1", "workers: 0"))  # below the minimum
    assert "paused" in raises(config.parse, edited("paused: false", "paused: no"))
    assert "shape_bar" in raises(config.parse, edited("shape_bar: 1.5", "shape_bar: high"))
    msg = raises(config.parse, edited("job_types: [Research, Fix, Feature]", "job_types: [Research, Magic]"))
    assert "Magic" in msg and "Feature" in msg  # lists the known names
    assert "limits_seconds" in raises(config.parse, edited("  lease: 900", "  leese: 900"))
    assert "missing" in raises(config.parse, "\n".join(x for x in TEMPLATE.read_text().splitlines() if not x.startswith("  ci:")))
    assert "required" in raises(config.parse, "\n".join(x for x in TEMPLATE.read_text().splitlines() if not x.startswith("workers:")))
    assert "digest_time" in raises(config.parse, edited('"08:00"', '"8am"'))
    assert "enabled_repos" in raises(config.parse, edited("example-org/demo-repo", "no-slash"))
    assert "park_bar" in raises(config.parse, edited("park_bar: 0.75", "park_bar: 2.0"))
    assert "heartbeat" in raises(config.parse, edited("heartbeat_seconds: 300", "heartbeat_seconds: 900"))
    assert "readiness_overrides" in raises(config.parse, edited("readiness_overrides:\n", "readiness_overrides:\n  a/b: 2\n"))
    assert config.parse(edited("readiness_overrides:\n", "readiness_overrides:\n  a/b: 0\n"))["readiness_overrides"] == {"a/b": 0}


def test_triage_group():
    t, fields = config.load(TEMPLATE)["triage"], ontology.parse((ontology.DIR / "fields.yaml").read_text())["issue-fields"]
    assert list(t["confidence_weight"]) == fields["Confidence"]["options"] and list(t["effort"]) == fields["Size"]["options"]
    assert "missing L" in raises(config.parse, edited("    L: 4\n", ""))
    assert "'XL'" in raises(config.parse, edited("nitpick_size: S", "nitpick_size: XL"))
    assert "nitpick_value" in raises(config.parse, edited("nitpick_value: 1 ", "nitpick_value: 1.5 "))
    without = re.sub(r"(?m)^triage:.*\n(  .*\n)+", "", TEMPLATE.read_text())
    assert config.parse(without)["triage"] is None  # an older site config still loads


def test_discord_group():
    d = config.load(TEMPLATE)["discord"]
    assert (d["category"], d["needs_you"], d["daily"], d["controls"]) == (None, "needs-you", "daily", "controls")
    assert "discord.daily" in raises(config.parse, edited("  daily: daily ", "  daily: Daily.News "))  # Discord would change such a name
    without = re.sub(r"(?m)^discord:.*\n(  .*\n)+", "", TEMPLATE.read_text())
    assert config.parse(without)["discord"] is None  # an older site config still loads


def test_telemetry_keys_may_be_left_out():
    c = config.load(TEMPLATE)
    assert c["stuck_seconds"] == 7200 and c["results_repo"] == "example-org/demo-repo"
    without = "\n".join(x for x in TEMPLATE.read_text().splitlines() if not x.startswith(("stuck_seconds:", "results_repo:")))
    c = config.parse(without)
    assert c["stuck_seconds"] is None and c["results_repo"] is None
    assert "results_repo" in raises(config.parse, edited("results_repo: example-org/demo-repo", "results_repo: demo-repo"))


def test_load_same_object_until_content_changes_and_one_event():
    with tempfile.TemporaryDirectory() as d:
        f, ev = Path(d) / "site.yaml", Path(d) / "events.jsonl"
        f.write_text(TEMPLATE.read_text())
        a = config.load(f, events_file=ev)
        assert config.load(f, events_file=ev) is a and not ev.exists()  # first read and unchanged reads: no event
        f.write_text(edited("paused: false", "paused: true", f.read_text()))
        b = config.load(f, events_file=ev)
        assert b is not a and b["paused"] is True and config.load(f, events_file=ev) is b
        lines = ev.read_text().splitlines()
        assert len(lines) == 1, lines
        e = json.loads(lines[0])
        assert e["what"] == config.EVENT_WHAT and e["item"].startswith("site.config.")
        f.write_text("workers: many\n")  # a bad edit raises and the last good config stays
        raises(config.load, f, events_file=ev)
        f.write_text(edited("paused: false", "paused: true", TEMPLATE.read_text()))
        assert config.load(f, events_file=ev) is b and len(ev.read_text().splitlines()) == 1


def test_protected_paths():
    c = config.load(TEMPLATE)
    for p in (".github/workflows/ci.yml", ".github/CODEOWNERS", "CLAUDE.md", "factory/rules/a.md", "./CLAUDE.md"):
        assert config.is_protected(p, c), p
    for p in ("src/app.py", "docs/CLAUDE.md", "x.github/a", "github/a"):
        assert not config.is_protected(p, c), p
    c2 = config.parse(edited('[CLAUDE.md, AGENTS.md, "factory/**"]', '["src/*.py", "**/secrets.txt"]'))
    assert config.is_protected(".github/x", c2) and config.is_protected("src/a.py", c2) and config.is_protected("a/b/secrets.txt", c2)
    assert not config.is_protected("src/a/b.py", c2) and not config.is_protected("CLAUDE.md", c2)


def lint(*paths):
    r = subprocess.run([sys.executable, "-I", str(LINT), *map(str, paths)], check=False, capture_output=True, text=True)
    return r.returncode, r.stdout


def test_lint_flags_planted_number_and_ontology_name_and_passes_on_main():
    with tempfile.TemporaryDirectory() as d:
        bad = Path(d) / "bad.py"
        bad.write_text("LEASE = 900\n")
        rc, out = lint(bad)
        assert rc == 1 and "900" in out
        bad.write_text("def f(x):\n    return x == 'Building'\n")
        rc, out = lint(bad)
        assert rc == 1 and "Building" in out
        bad.write_text("BAR = 1.5\n")
        assert lint(bad)[0] == 1
        ok = Path(d) / "ok.py"
        ok.write_text('"""Docstring about Building 900."""\nx = [1, 2][0]\ny = "abc"[:9]\nz = 0\nw = 4500  # lint: ok test\n')
        assert lint(ok) == (0, "")
    rc, out = lint()  # the default scan: lib/v1/ and bin/factory
    assert rc == 0, out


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
