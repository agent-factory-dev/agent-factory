"""A fake GitHub client for tests: items and their project fields in memory. One module per area joins it (D09 onward)."""


class FakeGH:
    org = "lab"

    def __init__(self, items=None):
        self.items = {k: dict(v) for k, v in (items or {}).items()}
        self.writes = []  # (item, fields) in order

    def get_fields(self, item):
        return dict(self.items.get(item, {}))

    def set_fields(self, item, fields):
        self.items.setdefault(item, {}).update(fields)
        self.writes.append((item, dict(fields)))
