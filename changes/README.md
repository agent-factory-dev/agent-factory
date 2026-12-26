# Changes since the last release

Each pull request that changes the program adds one file here, `<any-name>.md`: the kind on the first line, an empty line, then one or more plain sentences for the changelog, written for somebody who uses the factory.

```
kind: fixed

`factory status` no longer stops when the board is empty.
```

| Kind | When |
|---|---|
| `breaking` | Something that worked before works differently or is gone |
| `new` | Something the factory could not do before |
| `fixed` | Something that did not work as it should |

- One file is one kind; a pull request that needs two kinds adds two files. Each paragraph becomes one line of the changelog; lists and headings are refused.
- A wrong kind or text in a file that is on `main` can be corrected by editing it. The edit does not count as the file that a change to the program adds. Such a file is not renamed or removed, unless it cannot be used, for example because its kind is unknown; a pull request that takes a change back adds a file that says so.
- Which files are not part of the program is the list `INTERNAL` in [`tools/release.py`](../tools/release.py). A pull request that changes only those needs no file here.
- `tools/release.py prepare` moves the texts to `CHANGELOG.md` and removes the files: [releasing](../docs/releasing.md).
