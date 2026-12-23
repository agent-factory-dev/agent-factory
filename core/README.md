# core/

The ontology: the one list of names the code may use (states, allowed moves, fields, ticket types) and what they mean.

| Name | What it is |
|---|---|
| `ontology-v1/` | The program's ontology, one file per topic |
| `ontology.yaml`, `ontology.py` | The prototype's list and its reader. Kept because the project tool still uses it: `factory-event` checks its stages and held reasons, and `factory-dashboard` draws its columns from it |
