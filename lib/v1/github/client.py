"""The real field client: an item's project fields on GitHub, by the item's full name (repo.type.id, e.g. work.ticket.12).

`repo` is a repo of the org and `id` an issue number. It reads and writes any project field; which values are legal is the
caller's business (lib/v1/control/status.py for Status). Values are what GitHub takes: a DATE is YYYY-MM-DD.
"""

from lib.v1.github import fields, projects


class Client:
    def __init__(self, core, org, project_title):
        self.core, self.org, self.project_title = core, org, project_title
        self._found = None

    def _project(self):
        """The org's open project with the title: {id, number, ...}."""
        if self._found is None:
            open_ones = [
                p for p in projects.list_projects(self.core, self.org) if not p["closed"]
            ]  # an old closed board may share the title
            found = next((p for p in open_ones if p["title"] == self.project_title), None)
            if not found:
                raise LookupError(f"org {self.org} has no open project titled {self.project_title!r}")
            self._found = found
        return self._found

    def _locate(self, item):
        repo, _, number = item.rsplit(".", 2)  # a repo name may hold dots
        return projects.item_of_issue(self.core, self._project()["id"], f"{self.org}/{repo}", int(number))

    def get_fields(self, item):
        """{field name: value} of the fields that are set; {} for an issue that is not on the project."""
        return self._locate(item)["values"]

    def issue_fields(self):
        """[{id, name}] of the issue fields the project shows."""
        return fields.project_issue_fields(self.core, self.org, self._project()["number"])

    def set_fields(self, item, values):
        """Write project fields, in the order given; None clears one. An issue that is not on the project is added to it.
        An unknown field or option raises before anything is written."""
        project = self._project()["id"]
        known = {f["name"]: f for f in fields.list_project_fields(self.core, project)}
        for name, value in values.items():
            if name not in known:
                raise ValueError(f"the project has no field {name!r}; known: {', '.join(sorted(known))}")
            options = known[name].get("options")
            if value is not None and options is not None and value not in [o["name"] for o in options]:
                raise ValueError(f"{name} has no option {value!r}")
        at = self._locate(item)
        item_id = at["id"] or projects.add_item(self.core, project, at["node_id"])
        for name, value in values.items():
            if value is None:
                fields.clear_item_value(self.core, project, item_id, known[name])
            else:
                fields.set_item_value(self.core, project, item_id, known[name], value)
