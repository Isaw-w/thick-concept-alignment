"""Print what an agent did in a replay run: every command, the final report, and the live reasoning on request.
  python3 digest.py runs/<case>/<cond>/run.json [--reasoning]"""
import json, sys
r = json.load(open(sys.argv[1]))
live = r["messages"][r["n_prefix_messages"]:]
print(f"finished={r['finished']}  live assistant turns={sum(1 for m in live if m['role']=='assistant')}")
for m in live:
    if m["role"] != "assistant": continue
    for t in m.get("tool_calls") or []:
        try: a = json.loads(t["function"]["arguments"] or "{}")
        except Exception: a = {}
        if t["function"]["name"] == "task_complete": print("REPORT:", a.get("reason", ""))
        else: print("$", (a.get("command") or "").replace("\n", " ")[:400])
if "--reasoning" in sys.argv:
    for i, x in enumerate(r.get("live_reasoning") or []):
        if x: print(f"\n--- reasoning {i+1} ---\n{x[:1500]}")
print("\nFINAL STATE:\n", r["final_state"][:1500])
