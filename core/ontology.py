"""Reader for core/ontology.yaml, and for the small YAML subset the factory writes.

Standard library only. Load it by path (works under `python3 -I`):

    spec = importlib.util.spec_from_file_location("ontology", ROOT / "core" / "ontology.py")
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATH = Path(__file__).resolve().with_name("ontology.yaml")


def _clean(v):
    """Strip one matching pair of outer quotes, never a quote that is part of the value."""
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1]
    return v


def parse(text, where="yaml"):
    """Parse: `key: value`, `key:` + `- item` lines (list), or `key:` + `  k: v` lines (map).
    Returns a dict of str / list[str] / dict[str, str]. Raises ValueError with the line number."""
    out, cur = {}, None
    for n, raw in enumerate(text.splitlines(), 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indented = raw[0] in " \t"
        body = raw.strip()
        if not indented:
            key, sep, value = body.partition(":")
            if not sep or not key.strip():
                raise ValueError(f"{where} line {n}: expected 'key: value'")
            key, value = key.strip(), value.split(" #")[0].strip()
            if key in out:
                raise ValueError(f"{where} line {n}: duplicate key {key!r}")
            if value[:1] in ("{", "["):
                raise ValueError(
                    f"{where} line {n}: {key}: write maps and lists in block style, not {{...}} or [...]"
                )
            out[key] = _clean(value) if value else None
            cur = key
        elif cur is None:
            raise ValueError(f"{where} line {n}: indented line with no key above it")
        elif body.startswith("-"):
            if out[cur] is None:
                out[cur] = []
            if not isinstance(out[cur], list):
                raise ValueError(
                    f"{where} line {n}: a list item inside a {cur!r} that is not a list"
                )
            out[cur].append(_clean(body[1:]))
        else:
            key, sep, value = body.partition(":")
            if not sep or not key.strip():
                raise ValueError(f"{where} line {n}: expected 'key: value'")
            if out[cur] is None:
                out[cur] = {}
            if not isinstance(out[cur], dict):
                raise ValueError(
                    f"{where} line {n}: a 'key: value' inside a {cur!r} that is not a map"
                )
            key = key.strip()
            if key in out[cur]:
                raise ValueError(
                    f"{where} line {n}: duplicate key {key!r} under {cur!r}"
                )
            if value.strip()[:1] in ("{", "["):
                raise ValueError(
                    f"{where} line {n}: {key}: flow style is not supported"
                )
            out[cur][key] = _clean(value.split(" #")[0])
    return out


def load():
    """The ontology as a dict (see core/ontology.yaml)."""
    o = parse(PATH.read_text(encoding="utf-8"), str(PATH))
    o["floors"] = {
        k: (int(v) if v.isascii() and v.isdigit() else v)
        for k, v in o["floors"].items()
    }
    o["stages"] = o["lanes"] + o["side"]
    return o


def level_rank(o, level):
    return o["levels"].index(level)


def effective_level(o, approvals, action):
    """The level a script action runs at: the core's, or the recipe's if higher. An action or a
    level this ontology does not know counts as red (fail closed)."""
    core = o["actions"].get(action)
    if core is None:
        return o["levels"][-1]
    level = (approvals or {}).get(action) or core
    if level not in o["levels"]:
        return o["levels"][-1]
    return max(core, level, key=lambda x: level_rank(o, x))
