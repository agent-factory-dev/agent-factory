# Working rules

## Session names
The design record (`design/`) lives only on the `design` branch, not on `main`, so the session names are listed here once.

| Role | Session |
| --- | --- |
| Funnel | factory-funnel |
| Worker | factory-worker |
| Idea | factory-ontology, factory-refinement, agent-factory-fde |
| Watcher | factory-watcher |

## Running the test suite
- At most 2 full test suites (`tests/run-all.sh` with no pattern) at once on one Mac. More than that starves them all: on 2026-12-18, seven builders' full suites ran at once and stalled every PR for about 18 hours. `run-all.sh` warns when it starts as a third. This is a machine limit, not an item cap.
- Builders run their touched tests freely (`tests/run-all.sh --noclaude <pattern>`); full suites queue.
- A builder or suite silent for over an hour gets checked for real (what is running, what is stuck), not waited on.
