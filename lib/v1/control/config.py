"""The v1 site config: load, validate against core/ontology-v1/config-schema.yaml, re-read when the content changes.

Every value the factory runs on (bars, limits, timeouts, intervals in seconds, models, digest time, enabled repos, ...)
lives in the config file, never in code (tools/lint_hardcoded.py fails CI when it does).

`load(path)` returns the same dict object until the file's content hash changes. A change that validates writes one
`config-changed` event; a change that does not validate raises ConfigError and the last good config stays cached.
Standard library only; the YAML subset reader is lib/v1/control/ontology.py's.
"""

import hashlib
import posixpath
import re
from pathlib import Path

from lib.v1.control import board_fields, events, ontology

SCHEMA = ontology.DIR / "config-schema.yaml"
ALWAYS_PROTECTED = (".github/**",)  # never auto-merged, whatever the config says
EVENT_WHAT = "config-changed"
_NUMBER = re.compile(r"-?\d+\.\d+")
_GLOB_TOKEN = re.compile(r"\*\*/|\*\*|\*|\?|[^*?]+")
_GLOB_PART = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}
_REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")


class ConfigError(ValueError):
    pass


def _names(kind, ont):
    issue_fields = board_fields.spec(ont)["issue-fields"]
    kinds = {
        "state": ont.states,
        "jobtype": ont.jobtypes,
        "block-reason": ont.block_reasons,
        "source": ont.sources,
        "limit": {t["limit"] for t in ont.timeouts},
        "size": issue_fields["Size"]["options"],
        "confidence": issue_fields["Confidence"]["options"],
    }
    if kind not in kinds:
        raise ConfigError(f"schema: unknown name kind {kind!r}; known: {', '.join(sorted(kinds))}")
    return kinds[kind]


def _scalar(spec, v, where, ont, node):
    """Check one value against a scalar type; returns it (a float written as 1.5 comes back as a float)."""
    if spec == "bool":
        ok = isinstance(v, bool)
    elif spec == "int":
        ok = isinstance(v, int) and not isinstance(v, bool)
    elif spec == "number":
        if isinstance(v, str) and _NUMBER.fullmatch(v):  # the YAML subset reads 1.5 as text
            v = float(v)
        ok = isinstance(v, int | float) and not isinstance(v, bool)
    elif spec == "str":
        ok = isinstance(v, str) and v != ""
        if ok and node.get("pattern") and not re.fullmatch(node["pattern"], v):
            raise ConfigError(f"{where}: {v!r} does not match {node['pattern']}")
    elif spec == "repo":
        ok = isinstance(v, str) and bool(_REPO.fullmatch(v))
    elif spec.startswith("name:"):
        ok = isinstance(v, str)
        if ok:
            try:
                kind = spec.removeprefix("name:")
                ont._check(kind, v, _names(kind, ont))
            except ontology.UnknownName as e:
                raise ConfigError(f"{where}: {e}") from e
    else:
        raise ConfigError(f"schema: unknown type {spec!r} at {where}")
    if not ok:
        raise ConfigError(f"{where}: expected {spec}, got {v!r}")
    if isinstance(v, int | float) and not isinstance(v, bool):
        if "min" in node and v < node["min"]:
            raise ConfigError(f"{where}: {v} is below the minimum {node['min']}")
        if "max" in node and v > node["max"]:
            raise ConfigError(f"{where}: {v} is above the maximum {node['max']}")
    return v


def _check(node, v, where, ont):
    t = node["type"]
    if t == "enum":
        if v not in node["values"]:
            raise ConfigError(f"{where}: {v!r} is not one of {', '.join(map(str, node['values']))}")
        return v
    if t == "list":
        if not isinstance(v, list):
            raise ConfigError(f"{where}: expected a list, got {v!r}")
        return [_scalar(node["of"], x, f"{where}[{i}]", ont, node) for i, x in enumerate(v)]
    if t == "map":
        v = {} if v is None else v
        if not isinstance(v, dict):
            raise ConfigError(f"{where}: expected a map, got {v!r}")
        out = {k: _scalar(node["values"], x, f"{where}.{k}", ont, node) for k, x in v.items()}
        for k in v:
            _scalar(node["names"], k, f"{where} key {k!r}", ont, {})
        if node.get("all-names"):
            missing = [n for n in sorted(_names(node["names"].removeprefix("name:"), ont)) if n not in v]
            if missing:
                raise ConfigError(f"{where}: missing {', '.join(missing)}")
        return out
    if t == "group":
        if not isinstance(v, dict):
            raise ConfigError(f"{where}: expected a group of keys, got {v!r}")
        return _group(node["keys"], v, where, ont)
    return _scalar(t, v, where, ont, node)


def _group(keys, data, where, ont):
    unknown = [k for k in data if k not in keys]
    if unknown:
        raise ConfigError(f"{where or 'config'}: unknown key {unknown[0]!r}; known: {', '.join(keys)}")
    out = {}
    for k, node in keys.items():
        here = f"{where}.{k}" if where else k
        if data.get(k) is None and node["type"] != "map":
            if node.get("optional"):
                out[k] = None
                continue
            raise ConfigError(f"{here}: required")
        out[k] = _check(node, data[k], here, ont)
    return out


def validate(data, ont=None, schema=None):
    """Check a parsed config against the schema; returns the config with numbers typed. Raises ConfigError."""
    ont = ont or ontology.default()
    if schema is None:
        schema = ontology.parse(SCHEMA.read_text(encoding="utf-8"), str(SCHEMA))
    if not isinstance(data, dict):
        raise ConfigError("config: expected key: value lines")
    cfg = _group(schema["keys"], data, "", ont)
    if cfg["park_bar"] >= cfg["shape_bar"]:
        raise ConfigError("park_bar must be below shape_bar")
    if cfg["triage"] and cfg["triage"]["nitpick_value"] >= cfg["shape_bar"]:
        raise ConfigError("triage.nitpick_value must be below shape_bar")
    if cfg["heartbeat_seconds"] >= cfg["limits_seconds"]["lease"]:  # lint: ok
        raise ConfigError("heartbeat_seconds is too high: a claim would end before the next heartbeat keeps it")
    return cfg


def parse(text, where="config"):
    try:
        return validate(ontology.parse(text, where))
    except ontology.OntologyError as e:
        raise ConfigError(str(e)) from e


_cache = {}  # resolved path -> (content hash, config)


def load(path, who="code", events_file=None):
    """The config at `path`. The same object comes back until the file's content hash changes; a change writes one event."""
    path = Path(path).resolve()
    text = path.read_text(encoding="utf-8")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    old = _cache.get(path)
    if old and old[0] == digest:
        return old[1]
    cfg = parse(text, str(path))
    _cache[path] = (digest, cfg)
    if old:  # the first read has nothing to change from
        events.write(
            f"site.config.{digest[:12]}", who, EVENT_WHAT, old[0][:12], digest[:12], f"content of {path.name} changed", file=events_file
        )
    return cfg


def _glob(pattern):
    return re.compile("".join(_GLOB_PART.get(t) or re.escape(t) for t in _GLOB_TOKEN.findall(pattern)))


def is_protected(path, cfg):
    """Is this repo path one the factory never auto-merges: `.github/**` or a glob in the config's protected_paths?"""
    path = posixpath.normpath(str(path))
    return any(_glob(p).fullmatch(path) for p in (*ALWAYS_PROTECTED, *cfg["protected_paths"]))


def refinement_on(cfg):
    """Is refinement (triage and shaping) switched on? Also when the config does not say."""
    return cfg["refinement"] != "off"
