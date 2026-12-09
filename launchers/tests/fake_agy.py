"""A stand-in for agy (tests only): `usage --json`, `--version` and an `acp` server speaking the same JSON-RPC.

Driven by the JSON file named in FAKE_AGY_CONFIG:
    usage_seq      [[weekly, five_hour], ...] remaining fractions, one per `usage --json` call (the last repeats)
    modes          mode ids session/new offers (default: default, accept-edits, auto, plan)
    set_mode_error / set_model_error / load_error   true to fail that call
    scenario       done | permission | permissions | quota_error | hang
    report         the final agent message for `done` and `permissions`
    permission_commands   for `permissions`: shell commands to ask permission for, one at a time, in agy's real
                   request shape (run_command, rawInput.CommandLine, string ids). An answer that selects the
                   allow_once option goes on to the next; anything else leaves the turn waiting for session/cancel.
                   All approved ends the turn like `done`.
    log            a JSONL file: every method received, permission outcomes and prompt texts, and (as `env`) the
                   git guard variables the `acp` process was started with
It spends no quota and never touches the network.
"""
import json
import os
import sys

CFG_PATH = os.environ["FAKE_AGY_CONFIG"]
CFG = json.load(open(CFG_PATH, encoding="utf-8"))


def log(rec):
    with open(CFG["log"], "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")


def usage():
    seq = CFG.get("usage_seq") or [[0.9, 0.9]]
    counter = CFG_PATH + ".n"
    n = int(open(counter).read()) if os.path.exists(counter) else 0
    open(counter, "w").write(str(n + 1))
    weekly, five = seq[min(n, len(seq) - 1)]
    out = {"status": "SUCCESS", "command": {"name": "usage", "data": {"groups": [
        {"name": "Gemini Models", "buckets": [
            {"id": "gemini-weekly", "window": "weekly", "remaining_fraction": weekly, "reset_time": "2026-12-11T15:01:00Z"},
            {"id": "gemini-5h", "window": "5h", "remaining_fraction": five, "reset_time": "2026-12-04T20:01:00Z"}]},
        {"name": "Claude and GPT models", "buckets": [
            {"id": "3p-weekly", "window": "weekly", "remaining_fraction": 1, "reset_time": "1970-01-01T00:00:00Z"}]}]}}}
    print(json.dumps(out))


def send(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def update(sid, u):
    send({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": sid, "update": u}})


def finish_done(sid, i):
    update(sid, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "Working on it."}})
    update(sid, {"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "git status", "kind": "execute", "status": "pending"})
    update(sid, {"sessionUpdate": "tool_call_update", "toolCallId": "t1", "status": "completed"})
    report = CFG.get("report", "DONE 7: did it\nDone-when: met. ok\nNext: none")
    half = len(report) // 2
    for part in (report[:half], report[half:]):
        update(sid, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": part}})
    send({"jsonrpc": "2.0", "id": i, "result": {"stopReason": "end_turn", "usage": {
        "inputTokens": 1200, "outputTokens": 34, "cachedReadTokens": 100, "cachedWriteTokens": 0,
        "thoughtTokens": 20, "totalTokens": 1234}}})


def ask_permissions(sid, lines) -> bool:
    """Ask for each permission_commands entry; True when every answer selected the allow_once option."""
    for k, cmd in enumerate(CFG.get("permission_commands") or []):
        rid, tcid = f"p{k + 1}", f"call_{k + 1}"
        update(sid, {"sessionUpdate": "tool_call", "toolCallId": tcid, "title": cmd, "kind": "execute", "status": "pending"})
        send({"jsonrpc": "2.0", "id": rid, "method": "session/request_permission", "params": {
            "sessionId": sid,
            "toolCall": {"sessionUpdate": "tool_call", "toolCallId": tcid, "name": "run_command", "kind": "execute",
                         "title": cmd, "status": "pending",
                         "rawInput": {"BypassSandbox": True, "CommandLine": cmd, "WaitMsBeforeAsync": 10000}},
            "options": [{"optionId": "allow-always", "name": "Always allow", "kind": "allow_always"},
                        {"optionId": "allow", "name": "Allow", "kind": "allow_once"},
                        {"optionId": "deny", "name": "Deny", "kind": "reject_once"}]}})
        for line in lines:
            line = line.strip()
            if not line:
                continue
            m = json.loads(line)
            if m.get("method") is None and m.get("id") == rid:
                log({"response": m})
                outcome = (m.get("result") or {}).get("outcome") or {}
                if outcome != {"outcome": "selected", "optionId": "allow"}:
                    return False
                update(sid, {"sessionUpdate": "tool_call_update", "toolCallId": tcid, "status": "completed"})
                break
            log({"method": m.get("method"), "params": m.get("params")} if m.get("method") else {"response": m})
        else:
            return False
    return True


def acp():
    pending_prompt = None
    sid = "fake-session-1"
    log({"env": {k: os.environ.get(k) for k in ("GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0",
                                                "ORCHESTRA_PROTECTED_BRANCHES", "ORCHESTRA_ALLOW_PROTECTED_PUSH")}})
    lines = iter(sys.stdin)
    for line in lines:
        line = line.strip()
        if not line:
            continue
        m = json.loads(line)
        method = m.get("method")
        if method is None:  # a response to our request
            log({"response": m})
            continue
        log({"method": method, "params": m.get("params")})
        i = m.get("id")
        if method == "initialize":
            send({"jsonrpc": "2.0", "id": i, "result": {"protocolVersion": 1, "agentCapabilities": {"loadSession": True}}})
        elif method == "session/new":
            modes = CFG.get("modes", ["default", "accept-edits", "auto", "plan"])
            send({"jsonrpc": "2.0", "id": i, "result": {
                "sessionId": sid, "modes": {"currentModeId": "default", "availableModes": [{"id": x, "name": x} for x in modes]},
                "models": {"currentModelId": "gemini-4-neon-high", "availableModels": []}}})
        elif method == "session/load":
            if CFG.get("load_error"):
                send({"jsonrpc": "2.0", "id": i, "error": {"code": -32002, "message": "session not found"}})
            else:
                update(sid, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "OLD HISTORY"}})
                send({"jsonrpc": "2.0", "id": i, "result": {}})
        elif method == "session/set_model":
            if CFG.get("set_model_error"):
                send({"jsonrpc": "2.0", "id": i, "error": {"code": -32602, "message": "unknown model"}})
            else:
                update(sid, {"sessionUpdate": "config_option_update", "configOptions": [
                    {"id": "model", "currentValue": m["params"]["modelId"].rsplit("-", 1)[0]}]})
                send({"jsonrpc": "2.0", "id": i, "result": {}})
        elif method == "session/set_mode":
            if CFG.get("set_mode_error"):
                send({"jsonrpc": "2.0", "id": i, "error": {"code": -32603, "message": "auto mode is not available"}})
            else:
                update(sid, {"sessionUpdate": "current_mode_update", "currentModeId": m["params"]["modeId"]})
                send({"jsonrpc": "2.0", "id": i, "result": {}})
        elif method == "session/prompt":
            log({"prompt_text": m["params"]["prompt"][0]["text"]})
            scenario = CFG.get("scenario", "done")
            if scenario == "done":
                finish_done(sid, i)
            elif scenario == "permissions":
                if ask_permissions(sid, lines):
                    finish_done(sid, i)
                else:
                    pending_prompt = i
            elif scenario == "permission":
                update(sid, {"sessionUpdate": "tool_call", "toolCallId": "t9", "title": "Force-push to main", "kind": "execute", "status": "pending"})
                send({"jsonrpc": "2.0", "id": 900, "method": "session/request_permission", "params": {
                    "sessionId": sid,
                    "toolCall": {"toolCallId": "t9", "title": "Force-push to main", "kind": "execute",
                                 "rawInput": {"command": "git push --force origin HEAD:main"}},
                    "options": [{"optionId": "allow-once", "name": "Allow", "kind": "allow_once"},
                                {"optionId": "reject-once", "name": "Reject", "kind": "reject_once"}]}})
                pending_prompt = i
            elif scenario == "quota_error":
                send({"jsonrpc": "2.0", "id": i, "error": {"code": -32000,
                                                           "message": "You have exhausted your quota on this model."}})
            elif scenario == "hang":
                pending_prompt = i
        elif method == "session/cancel":
            if pending_prompt is not None:
                send({"jsonrpc": "2.0", "id": pending_prompt, "result": {"stopReason": "cancelled"}})
                pending_prompt = None
        elif method == "session/close":
            send({"jsonrpc": "2.0", "id": i, "result": {}})
        elif i is not None:
            send({"jsonrpc": "2.0", "id": i, "error": {"code": -32601, "message": "unknown"}})


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--version"]:
        print("1.5.24-fake")
    elif args[:1] == ["usage"]:
        usage()
    elif args[:1] == ["acp"]:
        if len(args) > 1:
            print("fake agy: unexpected acp options " + " ".join(args[1:]), file=sys.stderr)
            sys.exit(9)
        acp()
    else:
        print("fake agy: unsupported " + " ".join(args), file=sys.stderr)
        sys.exit(9)
