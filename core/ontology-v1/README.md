# Ontology v1

One YAML file per topic. Together they are the single source of every v1 name and meaning (SPEC.md, "Stance").
Load and validate them with `lib/v1/control/ontology.py`. An unknown name is an error that lists the known names, never a guess.
The prototype's `core/ontology.yaml` is a separate thing: [core/README.md](../README.md) says who still reads it.
Values (limits, bars, counts) are config, not ontology (D08): these files hold names and meanings; `limit:` keys name a config value.

| File | Holds |
|---|---|
| objects.yaml | object types, their properties, links |
| states.yaml | the one Status field's options |
| transitions.yaml | every allowed Status change (diagram 2's table) |
| fields.yaml | the org project, its project fields and issue fields, with options |
| views.yaml | the org project's saved views |
| timeouts.yaml | where each timer sends an item |
| blocks.yaml | the 4 block reasons and the owner's one step each; what a usage limit does, by state |
| jobtypes.yaml | Dump, Idea, Research, Fix, Feature |
| human-moves.yaml | what a human may do on the board, and how code answers any other move |
| sources.yaml | where an Idea comes from |
| events.yaml | the fields of an event |
