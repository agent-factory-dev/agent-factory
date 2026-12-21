# What the GitHub API cannot do (or we have not proved it can)

Written for D10. "Unproven" means the fake accepts the call but no live GitHub has been asked yet; D11's live smoke on the lab org settles each one. Where a line says "cannot", the factory works around it.

| Thing | State | What the factory does | Source |
|---|---|---|---|
| Built-in project workflows (auto-add, auto-close, set status on merge) | Cannot: no API to create or edit them; UI only | Code does all of it (set_status, the loop); workflows stay off | https://docs.github.com/en/issues/planning-and-tracking-with-projects/automating-your-project/using-the-built-in-automations |
| Project view filter and group-by | Unproven: `createProjectV2View` exists, and `filter` is passed; whether it saves filter or grouping is unconfirmed. Sort, slice and field-visibility are not in `projects.create_view` | If the filter does not stick, D13 sets it by hand once and documents it | https://docs.github.com/en/graphql/reference/mutations#createprojectv2view |
| Issue field values from issue forms | Cannot: forms set title, body, labels, type only | Code sets issue fields after the issue exists (`fields.set_issue_field_values`) | https://docs.github.com/en/communities/using-templates-to-encourage-useful-issues-and-pull-requests/syntax-for-issue-forms |
| Issue field REST shape | Unproven: path `/issues/{n}/issue-field-values`, the POST body and org `/issue-fields` follow the D10 Promise, not a doc page we have read | D11 smoke; the GraphQL `setIssueFieldValue` is the fallback | https://docs.github.com/en/rest/issues |
| Issue types | Up to 25 per org (the fake enforces it; a 26th is a 422) | `hierarchy.ensure_type` is idempotent; the ontology keeps to the cap | https://docs.github.com/en/issues/tracking-your-work-with-issues/configuring-issues/managing-issue-types-in-an-organization |
| Single-select option ids | Unproven: `updateProjectV2Field` replaces the whole option list; if GitHub re-ids kept options, items lose their value | `fields.add_options` resends existing options by name; D11 checks that item values survive | https://docs.github.com/en/graphql/reference/mutations#updateprojectv2field |
| Sub-issues | One parent per issue; up to 100 per parent and 8 levels deep; calls take the issue's database id, not its number | `hierarchy.add_sub_issue(child_id)` | https://docs.github.com/en/rest/issues/sub-issues |
| Blocked-by | Calls take the blocker's database id; GitHub caps links per issue | `hierarchy.add_blocked_by(blocker_id)` | https://docs.github.com/en/rest/issues/issue-dependencies |
| Project items | A project item's fields are separate from an issue's fields; reading both takes two calls | `projects.items` reads project fields; issue fields come from `get_issue_field_values` | https://docs.github.com/en/graphql/reference/objects#projectv2item |
