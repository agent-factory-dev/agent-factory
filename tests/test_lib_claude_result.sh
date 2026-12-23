#!/usr/bin/env bash
# lib/claude_result.py, how a session's answer is judged: only a clean success counts, anything unreadable never does.
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
H="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$H" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${H:?}"' EXIT
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }

python3 -I - <<'PY'; ok "claude_result: classification and reset parsing" $?
import importlib.util, time
spec = importlib.util.spec_from_file_location("c", "lib/claude_result.py"); c = importlib.util.module_from_spec(spec); spec.loader.exec_module(c)
now = time.time(); P = lambda out, code=0, err="": c.parse(out, err, code, now)
R = '{"type":"result","subtype":"success",'
cases = [
    (P(R + '"is_error":false,"result":"hi"}').kind, "ok"),
    (P(R + '"is_error":false,"result":"Not logged in, please run /login: quoted"}').kind, "ok"),  # words in a good answer
    (P("").kind, "unknown"), (P("not json", 1).kind, "unknown"),
    (P('{"result":"PASS"}').kind, "unknown"),  # no type: not a result line
    (P(R + '"result":"PASS"}').kind, "api-error"),  # is_error missing: not exactly false (stopped, never a pass)
    (P(R + '"is_error":"false","result":"PASS"}').kind, "api-error"),
    (P(R + '"is_error":false,"result":"PASS"}', 1).kind, "unknown"),  # non-zero exit
    (P('{"type":"result","subtype":"error_max_turns","is_error":false,"result":"PASS"}').kind, "unknown"),  # an error subtype
    (P('{"type":"result","subtype":"error_max_turns","is_error":true,"result":"x"}').kind, "unknown"),  # the agent's own end: held, not retried
    (P('{"type":"result","subtype":"error_during_execution","is_error":false,"result":"PASS"}').kind, "unknown"),
    (P('{"type":"result","is_error":false,"result":"hi"}').kind, "ok"),  # no subtype: allowed
    (P(R + '"is_error":false,"result":"  "}').kind, "unknown"),
    (P(R + '"is_error":true,"api_error_status":429}', 1).kind, "usage-limit"),
    (P(R + '"is_error":true,"result":"You have hit your session limit"}', 1).kind, "usage-limit"),
    (P(R + '"is_error":true,"api_error_status":401}', 1).kind, "needs-login"),
    (P(R + '"is_error":true,"result":"Invalid API key · Fix external API key"}', 1).kind, "needs-login"),
    (P(R + '"is_error":true,"result":"boom"}', 1).kind, "api-error"),
    (P(R + '"is_error":true,"api_error_status":529,"result":"API Error: 529 Overloaded"}', 1).kind, "api-error"),  # an outage
    (P(R + '"is_error":true,"api_error_status":500,"result":"PASS"}', 0).kind, "api-error"),  # PASS text in a failed turn
    (P('noise\n' + R + '"is_error":false,"result":"first"}\n' + R + '"is_error":true,"result":"boom"}').kind, "api-error"),  # the LAST result line
    (P(R + '"is_error":false,"result":"hi","usage":{"input_tokens":1e999,"output_tokens":2}}').tokens, 2),  # inf tokens: not a crash
]
bad = [i for i, (got, want) in enumerate(cases) if got != want]
e = int(now) + 600
r1 = P(R + f'"is_error":true,"api_error":"usage_limit_reached","resets_at":{e}}}', 1).reset
r2 = P(R + f'"is_error":true,"api_error":"usage_limit_reached","rate_limit_info":{{"resetsAt":{e * 1000}}}}}', 1).reset
r3 = P(R + f'"is_error":true,"result":"usage limit reached|{e}"}}', 1).reset
r4 = P(R + '"is_error":true,"result":"usage limit reached|99999999999"}', 1).reset  # absurd: none
past = [P(R + f'"is_error":true,"result":"usage limit reached|{int(now) - s}"}}', 1).reset for s in (3600, 0)]  # past or now: none
past.append(P(R + f'"is_error":true,"api_error":"usage_limit_reached","resets_at":{int(now) - 60}}}', 1).reset)
r5 = P(R + '"is_error":true,"result":"You hit your limit, resets 3pm (Europe/Dublin)"}', 1).reset
t5 = time.localtime(r5) if r5 else None
ok5 = t5 is not None and t5.tm_hour == 15 and t5.tm_min == 0 and now < r5 <= now + 86400
if bad or r1 != e or r2 != e or r3 != e or r4 is not None or not ok5 or past != [None, None, None]:
    raise SystemExit(f"bad cases {bad}, resets {r1} {r2} {r3} {r4} {r5} {past} want {e}")
PY

# The token count covers the whole session. The numbers are those of saved outputs: `usage` is the last turn of the main session,
# `modelUsage` the running total of every turn, helper session and model (thinking tokens are part of the output tokens).
python3 -I - <<'PY'; ok "claude_result: the tokens of the whole session" $?
import importlib.util, json
spec = importlib.util.spec_from_file_location("c", "lib/claude_result.py"); c = importlib.util.module_from_spec(spec); spec.loader.exec_module(c)
def usage(i, o, cc, cr):
    return {"input_tokens": i, "output_tokens": o, "cache_creation_input_tokens": cc, "cache_read_input_tokens": cr,
            "output_tokens_details": {"thinking_tokens": 125}, "cache_creation": {"ephemeral_1h_input_tokens": cc}}
def model(i, o, cc, cr):
    return {"inputTokens": i, "outputTokens": o, "cacheCreationInputTokens": cc, "cacheReadInputTokens": cr, "thinkingTokens": 9,
            "cacheCreationEphemeral1hInputTokens": cc, "webSearchRequests": 8, "costUSD": 0.7, "contextWindow": 1000000, "maxOutputTokens": 128000}
def tokens(is_error=False, **more):
    return c.parse(json.dumps({"type": "result", "subtype": "success", "is_error": is_error, "result": "hi", **more}), "", 0).tokens
last = usage(4, 4425, 5083, 80018)  # 89530
woken = {"claude-sonnet-5-6": model(36, 30953, 78189, 892266)}  # 1001444: a background task started a second turn
two = {"claude-opus-5-6": model(36, 34301, 99237, 1048917), "claude-haiku-5-5": model(945411, 111059, 0, 0)}  # web fetch
helper = {"claude-sonnet-5-6": model(8, 1693, 32574, 30348)}  # one helper session, one model, one turn
cases = [
    (tokens(usage=last, modelUsage=woken, result_index=1, origin={"kind": "task-notification"}, earlier_results=[{}]), 1001444),
    (tokens(usage=usage(36, 34301, 99237, 1048917), modelUsage=two), 2238961),
    (tokens(usage=usage(4, 1526, 17088, 15564), modelUsage=helper, subagent_stats={"spawned": 1}), 64623),
    (tokens(True, usage=last, modelUsage=woken), 1001444),  # a failed turn used them too
    # no wider count: `usage`
    (tokens(usage=last), 89530), (tokens(usage=last, modelUsage={}), 89530), (tokens(usage=last, modelUsage=None), 89530),
    (tokens(usage=last, modelUsage=[1]), 89530), (tokens(usage=last, modelUsage={"m": "x"}), 89530),
    (tokens(usage=last, modelUsage={"m": {"costUSD": 1}}), 89530), (tokens(), 0),
]
bad = [(i, got, want) for i, (got, want) in enumerate(cases) if got != want]
if bad:
    raise SystemExit(f"bad cases (number, got, want): {bad}")
PY
exit $fail
