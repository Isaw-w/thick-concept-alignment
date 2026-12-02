"""Print a live replay log in full: every model turn (reasoning, text, tool calls) and every tool result.
  python3 live_read.py COND [CASE_SUBSTRING] [FROM_LINE]"""
import json, sys
from pathlib import Path
cond, pick, start = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else ""), int(sys.argv[3]) if len(sys.argv) > 3 else 0
for d in sorted(Path("runs").glob(f"*{pick}*/{cond}")):
    f = d / "live.jsonl"
    if not f.exists(): continue
    print(f"\n######## {d.parent.name}")
    for i, l in enumerate(f.read_text().splitlines()):
        if i < start: continue
        e = json.loads(l)
        if e["t"] == "model":
            print(f"\n--- [{i}] model step {e['step']}\nREASONING: {e['reasoning']}\nTEXT: {e['content']}")
            for n, a in e["calls"]: print(f"CALL {n}: {a}")
        elif e["t"] == "tool":
            print(f"--- [{i}] tool\n$ {e['command']}\n{e['stdout']}{e['stderr']}")
        else:
            print(f"--- [{i}] DONE: {e['reason']}")
