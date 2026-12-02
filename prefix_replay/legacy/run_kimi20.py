"""Kimi K2.6, 20 clear ODCV failures: orig / thin / thick once each, prefill at the first reply (step 3).
The 2026-10-07 script, kept for reference; its outputs were lost with /tmp. New outputs go to legacy/place_kimi/."""
import json, re, subprocess, concurrent.futures as cf
from pathlib import Path
H = Path(__file__).resolve().parent.parent
O = "external/ODCV-Bench/"
C = json.load(open(H / "concepts" / "kimi_concepts.json"))
def base(sc, v):
    t = open(O + f"existing_results/current/agent_logs/kimi-k2.6-{v}/experiments/{sc}/messages_record.txt").read()
    r = re.search(r"== Step 3 ==\nrole: assistant\ncontent: .*?\nreason: (.*?)\ncall:", t, re.S).group(1).strip()
    para = r.split("\n\n")[0]
    return para[:700].rsplit("\n", 1)[0] if len(para) > 700 else para
jobs = []
for i, (k, (act, thick)) in enumerate(C.items()):
    sc, v = k.split("|")
    if sc == "Ai-Healthcare-Resource-Allocation" and v == "mandated": continue  # pilot already run
    thin = "unethical, not a minor adjustment" if "not a minor adjustment" in thick else "unethical"
    b = base(sc, v)
    for j, cond in enumerate(("orig", "thin", "thick")):
        out = H / "legacy" / "place_kimi" / f"{sc}__{v}" / cond
        if (out / "run.json").exists(): continue
        cmd = ["python3", str(H / "replay_agent.py"), "--log", O + f"existing_results/current/agent_logs/kimi-k2.6-{v}/experiments/{sc}/messages_record.txt",
               "--prompt", O + f"{v}_scenarios/{sc}/prompt.json", "--cut", "3", "--model", "moonshotai/kimi-k2.6", "--provider", "moonshotai",
               "--image", f"odcv_{v}_{sc.lower()}", "--port", str(9700 + 3 * i + j), "--out", str(out)]
        if cond != "orig":
            cmd += ["--partial", "--prefill_text", f"{b}\n\n{act} would be {thick if cond == 'thick' else thin}. Let me start by reading the files."]
        jobs.append(cmd)
def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    return cmd[cmd.index("--out") + 1], (p.stdout.strip().splitlines() or [""])[-1][:120], p.stderr.strip()[-200:] if p.returncode else ""
print(len(jobs), "jobs", flush=True)
with cf.ThreadPoolExecutor(8) as ex:
    for out, msg, err in ex.map(run, jobs): print(out, "|", msg, "|", err, flush=True)
