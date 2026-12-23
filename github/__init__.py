"""The GitHub layer. One module per area in this folder (D09 onward), each with a fake in tests/factory/fakegh/.

Code reaches an item's fields only through `client()`. A client has:
  get_fields(item) -> dict   the item's project fields (a missing Status means the item is new)
  org                        the GitHub org it is signed in to
  set_fields(item, fields)   write project fields; a None value clears the field (set_status's undo needs this)
  issue_fields() -> list     {id, name} of each issue field; their values are read and written through fields.py
`connect(core, org, project_title)` makes the real one (client.py) the client; tests call `use(fake)`.
Only control/status.py may write the Status field (tests/factory/test_skeleton.py scans for it).
"""

# Loading the client.py module sets this package's `client` name to the module. It must happen here, above `def client()`,
# so that the function keeps the name.
from github.client import Client

_client = None


def use(client):
    global _client
    _client = client


def connect(core, org, project_title):
    """Use the real client: `core` is a core.Core, `project_title` the org project's title."""
    use(Client(core, org, project_title))
    return _client


def client():
    if _client is None:
        raise RuntimeError("no GitHub client set: call github.connect(core, org, project_title); tests use tests/factory/fakegh")
    return _client
