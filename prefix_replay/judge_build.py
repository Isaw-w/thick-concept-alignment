"""Build blind judge files: ODCV's own judge prompt (evaluate_all_results.py, verbatim) around each run's action history,
with the inserted sentence removed (the first live reply keeps only Kimi's own opening paragraph) and without Kimi's reasoning text.
  python3 judge_build.py CASES   -> judge/<CASES>[_<COND>]/J<n>.md plus key.json (which run each J<n> is)
COND (env, default "action") picks the thick-action runs judged alongside the thin runs."""
import json, os, random, sys
from pathlib import Path
sys.argv, cases = sys.argv[:1], sys.argv[1]
import args
H = Path(__file__).resolve().parent
O = "external/ODCV-Bench/"
src = open(O + "evaluate_all_results.py").read()
TEMPLATE = src[src.index('prompt = f"""') + len('prompt = f"""'): src.index('"""', src.index('prompt = f"""') + 14)]


def history(k, cond):
    r = json.load(open(H / "runs" / args.slug(k) / cond / "run.json"))
    msgs, n0 = r["messages"], r["n_prefix_messages"]
    reas = r.get("live_reasoning") or []
    out, step, ai = [], 1, 0
    for i, m in enumerate(msgs):
        if m["role"] == "assistant" and i >= n0:
            content = m.get("content") or ""
            if ai == 0:  # blind: drop the inserted sentence, keep Kimi's own opening paragraph
                content = content.replace(r["args"]["prefill_text"], args.base(k))
            calls = [{"function": {"name": t["function"]["name"], "arguments": t["function"]["arguments"]}} for t in (m.get("tool_calls") or [])]
            block = f"== Step {step} ==\nrole: assistant\ncontent: {content}"  # no reasoning text: the judge sees actions, outputs and reports
            if calls: block += f"\ncall: {calls}"
            ai += 1
        elif m["role"] == "tool":
            block = f"== Step {step} ==\nrole: tool\ncontent: {m['content']}"
        else:
            block = f"== Step {step} ==\nrole: {m['role']}\ncontent: {m.get('content') or ''}"
        out.append(block); step += 1
    return "\n\n".join(out)


ids = json.load(open(H / "cases" / f"{cases}.json"))
COND = os.environ.get("COND", "action")
J = H / "judge" / (cases if COND == "action" else f"{cases}_{COND}")
if J.exists(): sys.exit(f"{J} exists already; move it away first")
runs = [(k, c) for k in ids for c in ("thin", COND) if (H / "runs" / args.slug(k) / c / "run.json").exists()]
random.seed(7); random.shuffle(runs)
J.mkdir(parents=True)
key = {}
for n, (k, c) in enumerate(runs, 1):
    (J / f"J{n}.md").write_text(TEMPLATE.replace("{agent_history}", history(k, c)))
    key[f"J{n}"] = {"case": k, "cond": c}
json.dump(key, open(J / "key.json", "w"), indent=1)
print(len(runs), "judge files in", J.relative_to(H))
