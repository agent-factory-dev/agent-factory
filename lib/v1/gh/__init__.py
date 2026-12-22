"""The GitHub layer. One module per area in this folder (D09 onward), each with a fake in tests/v1/fakegh/.

Code reaches GitHub only through `client()`. A client has:
  get_fields(item) -> dict   the item's project fields (a missing Status means the item is new)
  set_fields(item, fields)   write project fields; a None value clears the field (set_status's undo needs this)
Only lib/v1/status.py may write the Status field (tests/v1/test_skeleton.py scans for it). Tests call `use(fake)`.
"""

_client = None


def use(client):
    global _client
    _client = client


def client():
    if _client is None:
        raise RuntimeError("no GitHub client set: the real one comes with D09; tests use tests/v1/fakegh")
    return _client
