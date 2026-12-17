#!/usr/bin/env bash
# Item 02: factory-config returns a default, a site override, and refuses an out-of-range value.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "$AGENT_FACTORY_HOME"' EXIT
AR="$AGENT_FACTORY_HOME/areas"
mkdir -p "$AR/none/.factory" "$AR/over/.factory" "$AR/bad/.factory" "$AR/old/.factory"
for n in none over bad old; do echo "$n" > "$AR/$n/.factory/id"; done
printf 'send_backs: 3\nmodels:\n  builder: opus\n' > "$AR/over/.factory/site.yaml"
printf 'send_backs: 5\n' > "$AR/bad/.factory/site.yaml"
fail=0
eq() { [ "$2" = "$3" ] && echo "ok   $1" || { echo "FAIL $1: got '$2', want '$3'"; fail=1; }; }

eq "default send_backs" "$(bin/factory-config "$AR/none" send_backs)" 2
eq "default models.checker" "$(bin/factory-config "$AR/none" models.checker)" opus
eq "default finish" "$(bin/factory-config "$AR/none" finish)" local-merge
eq "override send_backs" "$(bin/factory-config "$AR/over" send_backs)" 3
eq "override models.builder" "$(bin/factory-config "$AR/over" models.builder)" opus
eq "unset key falls back" "$(bin/factory-config "$AR/over" models.checker)" opus
out="$(bin/factory-config "$AR/bad" send_backs 2>&1)"; code=$?
eq "out-of-range exit code" "$code" 2
case "$out" in *"send_backs"*"1 to 4"*) echo "ok   refusal message: $out";; *) echo "FAIL message: $out"; fail=1;; esac
printf 'held_after_minutes: 5\n' > "$AR/old/.factory/site.yaml"
out="$(bin/factory-config "$AR/old" send_backs 2>&1)"; code=$?
eq "a removed key (held_after_minutes) is refused: exit code" "$code" 2
case "$out" in *"unknown setting"*"held_after_minutes"*) echo "ok   removed key message: $out";; *) echo "FAIL removed key message: $out"; fail=1;; esac
[ "$fail" = 0 ] && echo "ALL PASSED" || { echo "FAILED"; exit 1; }
