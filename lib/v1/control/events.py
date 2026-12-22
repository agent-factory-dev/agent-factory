"""Append-only events, one per call, in the ontology's event schema (core/ontology-v1/events.yaml).

The file is $AGENT_FACTORY_HOME/events/v1.jsonl (default ~/.agent-factory). Events stay local in v1.
"""

import json
import os
from datetime import UTC, datetime
from pathlib import Path

from lib.v1.control import ontology


def path():
    home = Path(os.environ.get("AGENT_FACTORY_HOME") or Path.home() / ".agent-factory")
    return home / "events" / "v1.jsonl"


def write(item, who, what, frm, to, why, tokens=0, cost=0, duration=0, file=None):
    """Append one event and return it. `item` is the full name repo.type.id. Fields come from the ontology's schema."""
    known = ontology.default().event_fields
    for f in ontology.EVENT_FIELDS:  # `from` is a Python keyword, so the argument is `frm`
        if f not in known:
            raise ontology.UnknownName("event field", f, known)
    event = {"ts": datetime.now(UTC).isoformat(timespec="seconds"), "item": item}
    event.update(zip(ontology.EVENT_FIELDS, (who, what, frm, to, why, tokens, cost, duration), strict=True))
    f = Path(file) if file else path()
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(event) + "\n")
    return event
