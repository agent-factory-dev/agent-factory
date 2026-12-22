"""v1 models tests. Run: `tests/run-all.sh --noclaude v1_models` (tests/test_v1_models.sh runs this file as a script)."""

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from lib.v1.control import config, ontology
from lib.v1.delivery import models

TEMPLATE = ROOT / "templates" / "v1" / "site-config.yaml"
LINT = ROOT / "tools" / "lint_hardcoded.py"
OPUS, SONNET = "claude-opus-5-6", "claude-sonnet-5-6"


def test_session_args_for_each_role():
    c = config.load(TEMPLATE)
    opus = ["--model", OPUS, "--effort", "high", "--fallback-model", SONNET]
    sonnet = ["--model", SONNET, "--effort", "high"]  # its fallback is itself, which does nothing: no flag
    want = {
        "builder": opus,
        "reviewer": sonnet,
        "checker": sonnet,
        "shaper": opus,
        "triager": ["--model", "haiku", "--effort", "low"],
        "researcher": opus,
    }
    assert set(c["models"]) == set(want)
    for role, args in want.items():
        assert models.session_args(c, role) == args, role
    assert c["models"]["checker"]["fallback"] == SONNET and c["models"]["triager"]["fallback"] is None


def test_changed_config_counts_on_the_next_call():
    with tempfile.TemporaryDirectory() as d:
        f, ev = Path(d) / "site.yaml", Path(d) / "events.jsonl"
        f.write_text(TEMPLATE.read_text())
        assert models.session_args(config.load(f, events_file=ev), "builder")[1] == OPUS
        f.write_text(TEMPLATE.read_text().replace(f"model: {OPUS}\n    effort: high", "model: other\n    effort: max", 1))
        assert models.session_args(config.load(f, events_file=ev), "builder") == [
            "--model", "other", "--effort", "max", "--fallback-model", SONNET,
        ]  # fmt: skip


def test_unknown_role_fails_loudly():
    try:
        models.session_args(config.load(TEMPLATE), "plumber")
    except ontology.UnknownName as e:
        assert "plumber" in str(e) and "builder" in str(e)
    else:
        raise AssertionError("no error for an unknown role")


def test_config_rejects_bad_models():
    text = TEMPLATE.read_text()
    for old, new, want in (
        ("effort: low", "effort: huge", "models.triager.effort"),
        ("    effort: low\n", "", "models.triager.effort: required"),
        ("  triager:", "  plumber:", "plumber"),
    ):
        assert old in text, old
        try:
            config.parse(text.replace(old, new, 1))
        except config.ConfigError as e:
            assert want in str(e), e
        else:
            raise AssertionError(f"accepted {new!r}")


def lint(*paths):
    r = subprocess.run([sys.executable, "-I", str(LINT), *map(str, paths)], check=False, capture_output=True, text=True)
    return r.returncode, r.stdout


def test_lint_flags_model_names_and_effort_outside_models_py():
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "planted.py"
        for planted in (
            'M = "opus"',
            'M = "sonnet"',
            'M = "haiku"',
            f'M = "{OPUS}"',
            'M = "claude-newname-7-1"',
            'C = "claude -p --model haiku"',
            'C = "claude -p --effort high"',
            'C = ["claude", "--effort", "high"]',
            'C = f"claude --effort {1}"',
            'EFFORT = "high"',
            'C = {"effort": "high"}',
            'M = "opusplan"',
            'M = "claude-3-7"',
            'C = ["--model", "best"]',
        ):
            f.write_text(planted + "\n")
            rc, out = lint(f)
            assert rc == 1 and "session_args" in out, (planted, out)
        f.write_text('"""Docstring: opus --effort high."""\nA = "claude"\nB = "claude-config"\nC = "magnum-opuses"\nD = "high"\n')
        assert lint(f) == (0, "")
    assert lint(ROOT / "lib" / "v1" / "delivery" / "models.py") == (0, "")
    rc, out = lint()  # lib/v1/ and bin/factory as they are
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
