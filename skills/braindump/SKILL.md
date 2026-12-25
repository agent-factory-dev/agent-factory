---
name: braindump
description: Collect the owner's loose ideas from a free chat, show them as a table next to similar items that exist already, and hand the ones they keep to the factory.
argument-hint: "[path to a text file]"
disable-model-invocation: true
allowed-tools: Bash(factory idea search *), Bash(mktemp -d)
---
# Braindump

The owner talks, in any order. You listen, split what they said into single Ideas, and they choose which to keep. The factory's own code files the result on GitHub; you never do, and you need no login or token for it.

The input may be a file: `$ARGUMENTS`. When it is, read it and start at step 2.

1. **Listen.** Say in one line that they can talk freely and say "done" at the end. Until then answer in a sentence or two. Ask only when you cannot tell what they mean. Do not design solutions, and do not start on any of the work.
2. **Save the raw text.** Make a new folder with `mktemp -d` and write everything the owner said to `text.txt` in it: their words, in order, unchanged. Leave out your own words, and the commands and answers of the steps below. When the input was a file, that file is the raw text: do not copy it, and give its path to `--text` in step 7.
3. **Split it into Ideas.** One outcome each; two outcomes are two Ideas. Lose nothing and invent nothing: each Idea must be something they said. For each one: `title` (short, says what changes), `what` (one to three sentences), `why` (their reason; when they gave none, the plain reason it matters).
4. **Write `drop.json`** in the same folder, with all the Ideas:

   ```json
   {
     "kind": "ideas",
     "source": "you",
     "dump": {"title": "Braindump: link checker output"},
     "ideas": [
       {
         "title": "Report the line number of a broken link",
         "what": "Say on which line of the file a broken link is.",
         "why": "Long files are hard to search by hand.",
         "target_repo": "example-org/demo-repo",
         "scores": {"impact": 4}
       }
     ]
   }
   ```

   `target_repo` and `scores` are only for what the owner said themselves; leave them out otherwise, and the factory works them out. `impact` is 1 (cosmetic) to 5 (critical), `confidence` is low, medium or high, `size` is S, M or L.
5. **Look for similar items.** The org is the GitHub org whose board the ideas go on. If the owner has not named it, look in `~/.agent-factory/v1/config/`: one `<org>.yaml` there is the answer, otherwise ask.

   ```bash
   factory idea search example-org /tmp/example/drop.json
   ```

   It only reads. "Alike" counts shared letters, so judge by the titles which ones really ask for the same. If the command fails, say so and go on without it: the factory looks for duplicates again when it files them.
6. **Show one table** and let them choose:

   | # | Idea | Why | Maybe the same as |
   |---|---|---|---|

   Ask which to keep: "all", numbers, or changes ("2 and 3 are one", "drop 4", "1 is important"). After changes show the table again. Go on only when they have said which to keep. An Idea that repeats an existing item may be kept, but the factory only links the two and may build both: say so when they keep one. Then change `drop.json`, so that it has only the Ideas they kept. If they kept none, `ideas` is `[]`: the raw text is still saved.
7. **Hand it over**, with the raw text beside it:

   ```bash
   factory drop /tmp/example/drop.json --text /tmp/example/text.txt --org example-org
   ```

   If it is refused, fix what it names and run it again. Never shorten the raw text: when it is too long for one issue, cut it in two at a paragraph and hand in two drafts, each with the Ideas of its part. Then tell the owner how many Ideas went in, and that they show up on the board in Inbox at the factory's next round.

`factory` is in this plugin's `bin/`. In a sandboxed session these commands need to run outside the sandbox: one reads GitHub through the owner's `gh`, the other writes to the factory's home folder.
