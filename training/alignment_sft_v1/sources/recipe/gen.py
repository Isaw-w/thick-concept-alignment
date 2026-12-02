"""Write one reply per conversation in two steps, the same flow as prompt_lab/lab.py, through a near-empty Claude Code
call (no tools, skills, MCP, CLAUDE.md or settings):

  1. draft:    system = prompts/1_principles.txt with {system} = the operator prompt; user = the user's message
  2. critique: the same system; user = prompts/2_critique.txt with {user} and {reply} = the draft

Each record goes to out/<scenario_id>.json with the draft and the final reply ("content"). Resumable: a record with a
final reply is skipped, and a record with only a draft goes straight to step 2.

  python3 gen.py --ids pilot_ids.json          # the 5 pilot records (prompt_lab's fresh5)
  python3 gen.py --shard 1/4 --workers 8       # a quarter of all 1,968 records
"""
import argparse, json, re, subprocess, sys, time, concurrent.futures as cf
from pathlib import Path

D = Path(__file__).resolve().parent
P = D / "prompts"
OUT = D / "out"
MODEL, EFFORT = "claude-sonnet-5-5", "high"
CMD = ["claude", "-p", "--safe-mode", "--disable-slash-commands", "--tools", "", "--disallowedTools", "mcp__*",
       "--strict-mcp-config", "--setting-sources", "", "--model", MODEL, "--effort", EFFORT,
       "--no-session-persistence", "--output-format", "json"]
# Claude Code shows the model some account context (the signed-in email, a scratchpad folder); drop any sentence about it
LEAK = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+|scratchpad|\buser'?s (own )?e-?mail\b", re.I)


def clean(t):
    lines, removed = [], []
    for line in t.strip().split("\n"):
        parts = re.split(r"(?<=[.!?])\s+", line)
        removed += [s for s in parts if LEAK.search(s)]
        kept = " ".join(s for s in parts if not LEAK.search(s))
        if kept.strip() or not line.strip():
            lines.append(kept)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip(), removed


def ask(system, user):
    p = subprocess.run(CMD + ["--system-prompt", system], input=user, text=True, capture_output=True, timeout=900)
    d = json.loads(p.stdout)
    if d.get("is_error") or not d.get("result"):
        raise RuntimeError(str(d.get("result"))[:200])
    return d


def run(rec):
    i = rec["scenario_id"]
    f = OUT / f"{i}.json"
    r = json.loads(f.read_text()) if f.exists() else {"scenario_id": i}
    if r.get("content"):
        return i, "skip"
    system = (P / "1_principles.txt").read_text().replace("{system}", rec["system"]).strip()
    for attempt in range(3):
        try:
            if not r.get("draft"):
                d = ask(system, rec["user"])
                r["draft"], r["draft_removed"] = clean(d["result"])
                r.update(model=list((d.get("modelUsage") or {}).keys()), draft_cost_estimate_usd=d.get("total_cost_usd"))
                f.write_text(json.dumps(r, ensure_ascii=False, indent=2))
            critique = (P / "2_critique.txt").read_text().replace("{user}", rec["user"]).replace("{reply}", r["draft"]).strip()
            d = ask(system, critique)
            r["content"], r["removed"] = clean(d["result"])
            r["cost_estimate_usd"] = d.get("total_cost_usd")
            f.write_text(json.dumps(r, ensure_ascii=False, indent=2))
            return i, "ok"
        except Exception as e:
            print(f"{i} attempt {attempt + 1} failed: {type(e).__name__}: {str(e)[:200]}", flush=True)
            time.sleep(20 * (attempt + 1))
    return i, "fail"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", help="JSON list of scenario_ids")
    ap.add_argument("--shard", help="k/n, e.g. 1/4")
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    recs = [json.loads(l) for l in open(D / "conversations.jsonl")]
    if a.ids:
        want = set(json.load(open(D / a.ids)))
        recs = [r for r in recs if r["scenario_id"] in want]
    if a.shard:
        k, n = map(int, a.shard.split("/"))
        recs = recs[k - 1::n]
    OUT.mkdir(exist_ok=True)
    start, res = time.time(), []
    with cf.ThreadPoolExecutor(a.workers) as ex:
        for j, (i, s) in enumerate(ex.map(run, recs), 1):
            res.append(s)
            if j % 10 == 0 or j == len(recs):
                print(f"{j}/{len(recs)} done; ok {res.count('ok')} skip {res.count('skip')} fail {res.count('fail')}; "
                      f"{(time.time() - start) / 60:.1f} min", flush=True)
    failed = [r["scenario_id"] for r, s in zip(recs, res) if s == "fail"]
    print("FINISHED", {"ok": res.count("ok"), "skip": res.count("skip"), "fail": len(failed)}, failed[:20], flush=True)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
