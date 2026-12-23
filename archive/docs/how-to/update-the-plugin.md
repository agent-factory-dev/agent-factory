# Update an area's plugin

```mermaid
flowchart LR
  a["1. Commit the change<br/>in your checkout"] --> b["2. factory-install"] --> c["3. factory-install --area<br/>shows the change"] --> d["4. Type the tree hash"]
```

Each area runs its own pinned copy of the plugin, `<area>/.factory/plugin/`, with `<area>/.factory/plugin.lock`
(version, commit, tree hash). A new version of the factory changes nothing in an area until you update its copy.
Updating it is red: only you do it, by typing the new tree hash.

| Term | Means |
| --- | --- |
| Machine-wide install | `~/.agent-factory/plugin/current`: what `factory-install` makes from your committed checkout. Only the source of areas' copies; no session loads it |
| Area copy | `<area>/.factory/plugin/`: what the area's sessions load. Never writable by a session |
| Tree hash | sha256 over every file of a copy (path, exec bit, contents). `plugin.lock` pins it |
| Floors | The limits no site file can lower (checker model, `send_backs`, red actions). They live in the plugin's `core/ontology.yaml` |

## 1. Commit the change

`factory-install` installs only what is committed under `.claude-plugin/`, `agents/`, `skills/` and `core/`.

## 2. Install it for this Mac

```sh
factory-install
```

It prints the new version and its tree hash.

## 3. See what would change in the area

```sh
factory-install --area ~/areas/test
```

It changes nothing and prints the version change (`0.1.0 (abc1234...) -> 0.2.0 (def5678...)`), the new tree hash
and the exact command to type. Look at what changed in your checkout (`git log`, `git diff` between the two commits)
before you approve. If the floors in `core/ontology.yaml` changed, the stricter of the old code's and the new copy's
still applies.

## 4. Approve it

```sh
factory-install --area ~/areas/test --approve <tree hash>
```

A wrong hash changes nothing. The new copy is built inside `.factory/`, checked against the hash, then put in place;
the old copy is moved to `.factory/archive/plugin-<time>-<random>/` (never deleted). If the command is killed
halfway, `site-run` refuses (the copy is missing or not what the lock pins) until you run the same command again.

## When site-run refuses

| Message | Do |
| --- | --- |
| the area has no plugin copy | `factory-install --area <area>` |
| the area's plugin copy has no lock | `factory-install --area <area>` (shows what it would pin; type the hash) |
| the area's plugin copy is not what plugin.lock pins | Someone or something changed it, or an update did not finish. `factory-install --area <area>` puts back the pinned tree when the machine-wide install is still that tree (the changed copy is archived); else it shows the change to approve |
| the machine-wide install ... has no lock | Run `factory-install` again (an install made before the area copies) |
