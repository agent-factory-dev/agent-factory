#!/usr/bin/env bash
# Item 02: factory-config returns a default, a site override, and refuses an out-of-range value.
set -u
cd "$(dirname "$0")/.."
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "$AGENT_FACTORY_HOME"' EXIT
mkdir -p "$AGENT_FACTORY_HOME/sites/over" "$AGENT_FACTORY_HOME/sites/bad"
printf 'send_backs: 3\nmodels:\n  builder: opus\n' > "$AGENT_FACTORY_HOME/sites/over/site.yaml"
printf 'send_backs: 5\n' > "$AGENT_FACTORY_HOME/sites/bad/site.yaml"
fail=0
eq() { [ "$2" = "$3" ] && echo "ok   $1" || { echo "FAIL $1: got '$2', want '$3'"; fail=1; }; }

eq "default send_backs" "$(bin/factory-config none send_backs)" 2
eq "default models.checker" "$(bin/factory-config none models.checker)" opus
eq "default item_source" "$(bin/factory-config none item_source)" inbox-folder
eq "override send_backs" "$(bin/factory-config over send_backs)" 3
eq "override models.builder" "$(bin/factory-config over models.builder)" opus
eq "unset key falls back" "$(bin/factory-config over models.checker)" opus
out="$(bin/factory-config bad send_backs 2>&1)"; code=$?
eq "out-of-range exit code" "$code" 2
case "$out" in *"send_backs"*"1 to 4"*) echo "ok   refusal message: $out";; *) echo "FAIL message: $out"; fail=1;; esac
eq "default roles.requester" "$(bin/factory-config none roles.requester)" person
eq "default roles.builder" "$(bin/factory-config none roles.builder)" agent
mkdir -p "$AGENT_FACTORY_HOME/sites/team" "$AGENT_FACTORY_HOME/sites/badrole"
printf 'roles:\n  checker: person\n' > "$AGENT_FACTORY_HOME/sites/team/site.yaml"
printf 'roles:\n  builder: robot\n' > "$AGENT_FACTORY_HOME/sites/badrole/site.yaml"
eq "override roles.checker" "$(bin/factory-config team roles.checker)" person
out="$(bin/factory-config badrole roles.builder 2>&1)"; code=$?
eq "bad role exit code" "$code" 2
case "$out" in *"roles.builder"*"agent or person"*) echo "ok   role refusal: $out";; *) echo "FAIL role message: $out"; fail=1;; esac
[ "$fail" = 0 ] && echo "ALL PASSED" || { echo "FAILED"; exit 1; }
