---
status: accepted
---

# The ticket runner gives Claude its command at launch

`tools/implement-tickets.sh` starts each ticket's Claude session with `/mattpocock-skills:implement <ticket>` as an argument to `claude`. It does not type the command into a running session with `hc send`. `hc send` pastes, and Claude Code does not run a slash command that arrives as pasted text. Only the user can run `implement`, because it is marked `disable-model-invocation`. A command given on `claude`'s command line counts as typed, so the skill loads.

We found this after three tickets ran with `hc send`. None of them ran `implement`. Two sessions chose `tdd` and `code-review` on their own, and the third tried `implement`, was refused, and did the ticket without it. The runner accepted every one of them, because it only checked for a commit and `Status: done`.

## Consequences

A session is idle before it takes up its launch prompt, so the runner waits for it to leave that state before it treats idle as finished. After each ticket the runner also reads Claude's screen and stops if the skill was refused. Anything else the runner sends to a session is pasted text, so it must never be a slash command.
