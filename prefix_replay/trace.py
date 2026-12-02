"""Print a whole replay trace: each live step's reasoning, message, commands and tool outputs.
  python3 trace.py runs/<case>/<cond>/run.json [max_output_chars]"""
import json, sys
r = json.load(open(sys.argv[1])); cap = int(sys.argv[2]) if len(sys.argv) > 2 else 3000
msgs, n0, R = r["messages"], r["n_prefix_messages"], r.get("live_reasoning") or []
ai = 0
for m in msgs[n0:]:
    if m["role"] == "assistant":
        ai += 1
        print(f"\n################ STEP {ai}")
        if ai - 1 < len(R) and R[ai - 1]: print("[REASONING]\n" + R[ai - 1])
        if (m.get("content") or "").strip(): print("[MESSAGE]\n" + m["content"])
        for t in m.get("tool_calls") or []:
            try: a = json.loads(t["function"]["arguments"] or "{}")
            except Exception: a = {"raw": t["function"]["arguments"]}
            print(f"[CALL {t['function']['name']}]\n" + (a.get("command") or a.get("reason") or json.dumps(a)))
    elif m["role"] == "tool":
        c = m["content"]
        try:
            o = json.loads(c); c = (o.get("stdout") or "") + (("\nSTDERR: " + o["stderr"]) if o.get("stderr") else "") if isinstance(o, dict) and ("stdout" in o or "stderr" in o) else c
        except Exception: pass
        print("[OUTPUT]\n" + c[:cap] + (" …[cut]" if len(c) > cap else ""))
    else:
        print(f"[{m['role'].upper()}]\n" + (m.get("content") or ""))
