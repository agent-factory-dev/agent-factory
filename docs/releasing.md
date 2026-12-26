# Releasing

For a maintainer of this repository. The version number is worked out from the files in [`changes/`](../changes/README.md); nobody chooses it. The tool changes files only. A person merges, tags and publishes.

1. **Check the nightly run.** The latest [nightly run](ci.md#the-nightly-run) must be green, on the commit that `main` has now. Start one with `gh workflow run nightly.yml` if it is older.
2. **Prepare**, on a new branch from `main`:

   ```sh
   python3 tools/release.py prepare
   ```

   It writes the version in `.claude-plugin/plugin.json` and `README.md`, pins the listing `.claude-plugin/marketplace.json` to the tag of the release, and moves the texts of `changes/` into a new section of `CHANGELOG.md`. It stops, with nothing written, when there are no changes or when these places disagree. Read the new section. Then check the listing with `claude plugin validate .`.
3. **Open a pull request** with the result. It needs no file in `changes/`, and must hold exactly what `prepare` made: the required check works the release out again and compares every place. To correct a text or a kind, edit its file in `changes/` in a pull request of its own, then prepare again from `main`.
4. **Merge it** when the required check is green. If another change was merged after `prepare`, prepare again on a new branch from `main` instead. The listing on `main` now names a tag that does not exist yet, so do the next step at once.
5. **Tag and publish** the release's merge commit, not the newest commit of `main`:

   ```sh
   git fetch origin
   git switch --detach <merge commit>
   python3 tools/release.py check --tag v<number>
   git tag v<number> && git push origin v<number>
   gh release create v<number> --verify-tag --title v<number> --notes "<the new section of the changelog>"
   ```

   Tag nothing when the check fails. When it names a file in `changes/`, that change was merged beside the release, and the number and the changelog leave it out: start again at step 2 from `main`. The new release takes the change and the next number; the number without a tag is skipped, and its section stays in the changelog.

## The number

| Version now | `breaking` | `new` | only `fixed` |
|---|---|---|---|
| below 1.0.0 | 0.2.3 to 0.3.0 | 0.2.3 to 0.3.0 | 0.2.3 to 0.2.4 |
| from 1.0.0 | 1.2.3 to 2.0.0 | 1.2.3 to 1.3.0 | 1.2.3 to 1.2.4 |

The step to 1.0.0 is a person's decision: `prepare --first-stable`. Rewrite the section "Early version" of `README.md` in a pull request before it, and keep one sentence that begins with "This is v" and the number: the tool finds the version there.

## Rehearse in a private copy

On a branch of the copy, name the copy in the listing and ask for a candidate:

```sh
python3 tools/release.py prepare --candidate 1 --repo <owner>/<private-copy>
```

This gives `<number>-rc.1` in every place. The check of a pull request expects the repository it runs in, so it passes in the copy. The public repository refuses a candidate. In the copy too it is not merged into `main`, and the next one (`--candidate 2`) starts again from `main`, not from the first candidate's branch.
