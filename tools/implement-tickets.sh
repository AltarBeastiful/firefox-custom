#!/usr/bin/env bash
# Implement the open tickets one by one, each in a fresh Claude Code session, through herdr-core (hc).
#
# Run it from the repository:   tools/implement-tickets.sh
# Options (environment):
#   DRY_RUN=1          only print which tickets would run
#   CLAUDE_ARGS="..."  extra arguments for claude, e.g. "--permission-mode auto"
#
# For each ticket not yet "Status: done", it starts Claude in an hc terminal named
# "implementer" (watch it with `hc attach implementer`) with
# /mattpocock-skills:implement <ticket> as its first prompt, and waits. The command is given
# on claude's command line, not with `hc send`: a sent one arrives as pasted text, and Claude
# Code refuses to run a slash command from a paste. When Claude asks for permission, a
# desktop notification says so: answer in that terminal and the script carries on. After
# each ticket it checks that a commit was made and the ticket says "Status: done", and
# stops otherwise, leaving Claude open. Re-running resumes at the first ticket not done.
#
# Each session ends by writing a handoff note, .scratch/implement-notes/<ticket>.md (what
# was done, what surprised it, what the next tickets should know); the next session is
# pointed at the latest note. Claude's last screen is saved beside it as <ticket>.screen.txt.
set -euo pipefail

# Blockers first (see each ticket's "Blocked by" line).
TICKETS=(
  .scratch/release-readiness/issues/03-root-flag-matches-script.md
  .scratch/user-config/issues/04-self-explaining-options.md
  .scratch/install-record/issues/03-firefox-smoke-test.md
  .scratch/install-record/issues/01-record-module.md
  .scratch/install-record/issues/02-shared-files-keep-others.md
  .scratch/user-config/issues/01-check-before-asking.md
  .scratch/user-config/issues/02-one-config-per-profile.md
  .scratch/install-record/issues/04-gate-scripts-per-profile.md
  .scratch/install-record/issues/05-status-compares-with-disk.md
  .scratch/user-config/issues/03-wizard-keeps-choices.md
  .scratch/release-readiness/issues/01-find-profiles-everywhere.md
  .scratch/user-config/issues/05-reference-troubleshooting-security.md
  .scratch/release-readiness/issues/02-fix-wrong-docs.md
)
AGENT=implementer
NOTES=.scratch/implement-notes

note_of() { echo "$NOTES/$(basename "$(dirname "$(dirname "$1")")")-$(basename "$1")"; }

# The most recent handoff note, if any.
latest_note() { ls -t "$NOTES"/*.md 2>/dev/null | head -1 || true; }

cd "$(git rev-parse --show-toplevel)"

is_done() { grep -q '^Status: done' "$1"; }

pending=()
for t in "${TICKETS[@]}"; do
  [[ -f $t ]] || { echo "missing ticket: $t" >&2; exit 1; }
  is_done "$t" || pending+=("$t")
done
if ((${#pending[@]} == 0)); then
  echo "every ticket is done"
  exit 0
fi
printf 'to implement, in order:\n'; printf '  %s\n' "${pending[@]}"
[[ ${DRY_RUN:-} == 1 ]] && exit 0

command -v hc >/dev/null || { echo "hc (herdr-core) is needed" >&2; exit 1; }
command -v jq >/dev/null || { echo "jq is needed" >&2; exit 1; }
hc get "$AGENT" --json >/dev/null 2>&1 && {
  echo "a terminal named $AGENT already exists (left by a stopped run?): look at it with" \
       "'hc attach $AGENT', then 'hc kill $AGENT; hc rm $AGENT'" >&2
  exit 1
}

notify() {
  echo "$1"
  command -v notify-send >/dev/null && notify-send "implement-tickets" "$1" || true
}

# Claude's state as hc sees it: idle, working, done, blocked, error, unknown, or gone.
state() {
  hc get "$AGENT" --json 2>/dev/null \
    | jq -r 'if .state != "live" then "gone" else (.status.state // "unknown") end' || echo gone
}

stop() {
  notify "stopped: $1"
  echo "Claude is left open: hc attach $AGENT" >&2
  exit 1
}

# Wait until Claude settles (idle or done), handing permission prompts to the user.
settle() {
  local told=
  while :; do
    case "$(state)" in
      idle|done) return 0 ;;
      working) told=; hc wait "$AGENT" --timeout 600 >/dev/null 2>&1 || true ;;
      blocked)
        [[ $told ]] || notify "Claude needs you: hc attach $AGENT ($1)"
        told=1; sleep 15 ;;
      error) stop "Claude reported an error during $1" ;;
      gone) stop "Claude exited during $1" ;;
      *) sleep 5 ;;
    esac
  done
}

finish_agent() {
  hc kill "$AGENT" >/dev/null 2>&1 || true
  hc rm "$AGENT" >/dev/null 2>&1 || true
}

for ticket in "${pending[@]}"; do
  echo "== $ticket"
  before=$(git rev-parse HEAD)
  note=$(note_of "$ticket")
  previous=$(latest_note)
  prompt="/mattpocock-skills:implement $ticket"
  [[ $previous ]] && prompt+="
Before starting, read $previous: the handoff note of the previous ticket's session."
  prompt+="
When the work is committed, change the ticket's first line to \`Status: done\`. Then write a short
handoff note to $note (it is not committed): what you did, what surprised you or differs from the
ticket, and what the next tickets should know."
  mkdir -p "$NOTES"
  # shellcheck disable=SC2086  # CLAUDE_ARGS is split into arguments on purpose
  hc run --bg --json --name "$AGENT" --no-parent --no-notify --cwd "$PWD" \
    -- claude ${CLAUDE_ARGS:-} "$prompt" >/dev/null
  # Until it takes up the prompt it is idle, which settle would read as finished.
  for _ in $(seq 60); do [[ $(state) == idle || $(state) == unknown ]] || break; sleep 2; done
  [[ $(state) == idle ]] && stop "Claude did not take up $ticket"
  settle "$ticket"
  screen="${note%.md}.screen.txt"
  hc read "$AGENT" --lines 400 > "$screen" 2>/dev/null || true
  grep -q "couldn't run /mattpocock-skills:implement" "$screen" \
    && stop "Claude refused to run /mattpocock-skills:implement for $ticket"

  [[ -f $note ]] || echo "warning: no handoff note at $note" >&2
  if [[ $(git rev-parse HEAD) == "$before" ]] || ! is_done "$ticket"; then
    stop "$ticket has no new commit or is not marked done"
  fi
  finish_agent
  notify "done: $ticket"
done

notify "all tickets implemented"
