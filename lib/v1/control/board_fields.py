"""What core/ontology-v1/fields.yaml says the board has. lib/v1/setup/boardbuild/fields.py makes it so."""

from lib.v1.control import ontology

FILE = ontology.DIR / "fields.yaml"


def spec(onto=None):
    """What the board must have: {title, work-repo, status: (field, options), project-fields, issue-fields, types}."""
    onto = onto or ontology.default()
    data = ontology.parse(FILE.read_text(encoding="utf-8"), str(FILE))
    topics = {"block-reasons": onto.block_reasons, "sources": onto.sources}
    issue_fields = {}
    for name, f in data["issue-fields"].items():
        options = f.get("options")
        if "options-from" in f:
            options = list(topics[onto._check("options-from topic", f["options-from"], topics)])
        issue_fields[name] = {**f, "options": options, "was": f.get("was") or {}}
    return {
        "title": data["project"]["title"],
        "work-repo": data["work-repo"]["name"],
        "status": (onto.data["states"]["field"], list(onto.states)),
        "project-fields": data["project-fields"],
        "issue-fields": issue_fields,
        "types": {jt["github-type"]: jt["meaning"] for jt in onto.jobtypes.values()},
    }
