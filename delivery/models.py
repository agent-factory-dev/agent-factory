"""The model flags of every Claude session the factory starts, by role, from the site config's `models` group.

The only module that names these flags; model names and effort levels live in the config (tools/lint_hardcoded.py
fails on one anywhere else). Pass the config fresh from `config.load()` so an edit counts from the next session on.
"""

from control import ontology


def session_args(config, role):
    """The `claude` flags for a session of this role, e.g. for `["claude", "-p", *session_args(cfg, role)]`."""
    models = config["models"]
    if role not in models:
        raise ontology.UnknownName("role", role, models)
    m = models[role]
    args = ["--model", m["model"], "--effort", m["effort"]]
    if m["fallback"] and m["fallback"] != m["model"]:  # falling back to the same model does nothing
        args += ["--fallback-model", m["fallback"]]
    return args
