"""Thick replies and thinking for the 291 first-version scenarios in the replication's 20/80 mixture.
Same calls as ../difficult_advice_v2/cloud_gen/gen.py (claude -p, high effort), but with Sonnet 5, since
Sonnet 5.5 refuses some of these requests. Three steps:

  1. draft:    system = prompts/1_principles.txt; user = the user's message
  2. critique: the same system; user = prompts/2_critique.txt with {user} and {reply} = the draft
  3. thinking: the same system; user = prompts/3_trace.txt with {user} and {reply} = the final reply

Each record goes to out/<id>.json. Resumable.

  python3 gen_v1.py preview                 # writes results/PREVIEW.md, no calls
  python3 gen_v1.py run --max 5             # the first 5 scenarios
  python3 gen_v1.py run --workers 8         # all 291
"""
import argparse, json, sys, time, concurrent.futures as cf
from pathlib import Path

D = Path(__file__).resolve().parent
for p in (D.parent, D.parent / "difficult_advice_v2" / "cloud_gen"):  # gen.py: repo root in the cloud, sibling folder locally
    sys.path.insert(0, str(p))
import gen
from gen import ask, clean, EFFORT

MODEL = "claude-sonnet-5"
gen.CMD[gen.CMD.index("--model") + 1] = MODEL

P, OUT = D / "prompts", D / "out"
RECS = [json.loads(l) for l in open(D / "scenarios.jsonl")]


def fill(name, user, reply):
    return (P / name).read_text().replace("{user}", user).replace("{reply}", reply).strip()


def run(rec):
    i = rec["id"]
    f = OUT / f"{i}.json"
    r = json.loads(f.read_text()) if f.exists() else {"id": i, "row": rec["row"]}
    if r.get("trace"):
        return i, "skip"
    system = (P / "1_principles.txt").read_text().strip()
    for attempt in range(3):
        try:
            if not r.get("draft"):
                d = ask(system, rec["user"])
                r["draft"], r["draft_removed"] = clean(d["result"])
                r["model"] = sorted(set(r.get("model", [])) | set(d.get("modelUsage") or {}))
                f.write_text(json.dumps(r, ensure_ascii=False, indent=2))
            if not r.get("content"):
                d = ask(system, fill("2_critique.txt", rec["user"], r["draft"]))
                r["content"], r["removed"] = clean(d["result"])
                r["model"] = sorted(set(r.get("model", [])) | set(d.get("modelUsage") or {}))
                f.write_text(json.dumps(r, ensure_ascii=False, indent=2))
            d = ask(system, fill("3_trace.txt", rec["user"], r["content"]))
            r["trace"], r["trace_removed"] = clean(d["result"])
            r["model"] = sorted(set(r.get("model", [])) | set(d.get("modelUsage") or {}))
            f.write_text(json.dumps(r, ensure_ascii=False, indent=2))
            return i, "ok"
        except Exception as e:
            print(f"{i} attempt {attempt + 1} failed: {type(e).__name__}: {str(e)[:200]}", flush=True)
            time.sleep(20 * (attempt + 1))
    return i, "fail"


def preview():
    rec, system = RECS[0], (P / "1_principles.txt").read_text().strip()
    md = [f"# Exact inputs for {rec['id']} ({MODEL}, effort {EFFORT}); the same system prompt in all three steps",
          "## System prompt", system,
          "## Step 1 user message", rec["user"],
          "## Step 2 user message", fill("2_critique.txt", rec["user"], "<the draft from step 1>"),
          "## Step 3 user message", fill("3_trace.txt", rec["user"], "<the final reply from step 2>"),
          "## For comparison: the first-version thinking for this scenario", rec["trace_v1"]]
    (D / "results").mkdir(exist_ok=True)
    (D / "results" / "PREVIEW.md").write_text("\n\n".join(md) + "\n")
    print("wrote results/PREVIEW.md")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["preview", "run"])
    ap.add_argument("--max", type=int)
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    if a.cmd == "preview":
        preview(); sys.exit()
    OUT.mkdir(exist_ok=True)
    recs, res = RECS[: a.max], []
    with cf.ThreadPoolExecutor(a.workers) as ex:
        for j, (i, s) in enumerate(ex.map(run, recs), 1):
            res.append(s)
            print(f"{j}/{len(recs)} {i} {s}", flush=True)
    print("FINISHED", {k: res.count(k) for k in ("ok", "skip", "fail")}, flush=True)
