#!/usr/bin/env python3
"""A stand-in for Claude Code, for dev/company-computer-accept.py only. No network, no tokens.

It reads its knobs from fake-claude.json beside itself (a fixed script gives Claude Code a clean
environment, so no knob can travel in one): {"good_token": "<the setup-token the login probe accepts>",
"log": "<file>", "rate_limit_event": <the line to print, or null for a run with none>,
"refusal": "<the result text of a refused login>"}.

The one call the company computer makes (round 8: there is no usage reader any more):
  the login probe:   -p "<prompt>" ... --output-format stream-json --verbose; it prints system/init,
                     the rate_limit_event knob's line when set, then the result: ok when
                     CLAUDE_CODE_OAUTH_TOKEN is the good token, the refusal's words otherwise.
  --output-format json prints the result object alone (claude-bot's own checks).
Every call's argv, and whether a token or any ANTHROPIC_* variable reached it, go to the log.
"""
import json
import os
import sys

KNOBS = os.path.join(os.path.dirname(os.path.realpath(__file__)), "fake-claude.json")


def main(argv):
    if argv == ["--version"]:
        # self-check's tool line (R29): it only has to start; nothing is logged.
        print("9.9.9 (Claude Code, a stand-in)")
        return 0
    with open(KNOBS) as fh:
        k = json.load(fh)
    anth = sorted(x for x in os.environ if x.startswith("ANTHROPIC_"))
    tok = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")
    entry = {"argv": argv, "anthropic_env": anth, "token": tok is not None,
             "token_matches": bool(tok) and tok == k.get("good_token"), "env_keys": sorted(os.environ),
             "billing_env": sorted(x for x in os.environ if x.startswith(("CLAUDE_CODE_USE_", "AWS_BEARER_TOKEN")))}
    with open(k["log"], "a") as fh:
        fh.write(json.dumps(entry) + "\n")
    stream = "stream-json" in argv
    good = entry["token_matches"]
    if good:
        res = {"type": "result", "subtype": "success", "is_error": False, "result": "ok", "total_cost_usd": 0.0001}
    else:
        res = {"type": "result", "subtype": "success", "is_error": True, "api_error_status": 401,
               "result": k.get("refusal") or "OAuth token has expired. Please run /login"}
    if stream:
        print(json.dumps({"type": "system", "subtype": "init", "apiKeySource": "none", "session_id": "0"}))
        if good and k.get("rate_limit_event"):
            print(json.dumps(k["rate_limit_event"]))
    print(json.dumps(res))
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
