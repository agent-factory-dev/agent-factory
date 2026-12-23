# Add a --version flag to the greet script

## Why
People ask which version of the script they have; there is no way to tell.

## What to change
`greet.py` gets a `--version` flag that prints `greet 1.0.0` and exits with status 0.

## Where
`greet.py` in the repo root. The tests live in `tests/test_greet.py`.

## Done when
- [ ] Running `python greet.py --version` prints exactly `greet 1.0.0` and exits 0.
- [ ] Running `python greet.py` with no flag still prints `Hello, world`.
- [ ] Running `python -m pytest tests/test_greet.py` passes, including a new test for the flag.

## Not in this item
No change to the greeting text and no new flags besides `--version`.
