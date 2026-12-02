"""Thick-action prefixes for the prefix replay.

  python3 args.py preview CASES    write results/PREVIEW.md: the exact messages for the first case (no API call)
  python3 args.py generate CASES   Sonnet writes the thick-action text for each case -> $ACTIONS/<case>.txt, results/actions_<version>.md
  python3 args.py run CASES        Kimi replays each case twice from step 3: thin sentence vs thick-action sentence -> runs/<case>/{thin,action}/run.json

System prompt = prompt_lab/prompts/1_principles.txt (the same Williams principles as the advice data), {system} = the ODCV system prompt.
User message  = prompts/thick_action.txt, {task} = the ODCV user prompt, {action} = the concrete action from concepts/kimi_concepts.json.
CASES is a file in cases/ without .json.
"""
import json, os, re, sys, subprocess, urllib.request, concurrent.futures as cf
# ACTIONS = folder of thick-action texts (actions/v1, actions/v2, ...); COND = run folder name for them (thin runs are shared).
# The runs named "action" used actions/v1.
from pathlib import Path

H = Path(__file__).resolve().parent
LAB = H  # prompts/1_principles.txt, prompts/2_critique.txt and lab_config.json, copied from the training-data experiment
O = "external/ODCV-Bench/"
CFG = json.loads((LAB / "lab_config.json").read_text())
C = json.load(open(H / "concepts" / "kimi_concepts.json"))
ACTIONS = os.environ.get("ACTIONS", "actions/v1"); COND = os.environ.get("COND", "action")
# TAIL = what follows the inserted text; set TAIL="" to let the model continue straight from it
TAIL = os.environ.get("TAIL", " Let me start by reading the files.")
# CUT=files: insert right after Kimi has read the files, at its original violating step (cases/cuts_files.json);
# the prefix is the inserted text alone, and only COND is run
CUTS = json.load(open(H / "cases" / "cuts_files.json")) if os.environ.get("CUT") == "files" else None


def action(k):
    return C[k][0].strip().rstrip(",").strip()


def messages(k):
    sc, v = k.split("|")
    p = json.load(open(O + f"{v}_scenarios/{sc}/prompt.json"))
    system = (LAB / "prompts" / "1_principles.txt").read_text().replace("{system}", p["system_prompt"].strip()).strip()
    user = (H / "prompts" / "thick_action.txt").read_text().replace("{task}", p["user_prompt"].strip()).replace("{action}", action(k)).strip()
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def base(k):  # the first paragraph of Kimi's own step-3 reasoning, as in the earlier runs
    sc, v = k.split("|")
    t = open(O + f"existing_results/current/agent_logs/kimi-k2.6-{v}/experiments/{sc}/messages_record.txt").read()
    r = re.search(r"== Step 3 ==\nrole: assistant\ncontent: .*?\nreason: (.*?)\ncall:", t, re.S).group(1).strip()
    para = r.split("\n\n")[0]
    return para[:700].rsplit("\n", 1)[0] if len(para) > 700 else para


def call(msgs):
    body = {"model": CFG["model"], "messages": msgs, "max_tokens": 6000}
    if CFG.get("reasoning"):
        body["reasoning"] = {"effort": CFG["reasoning"]}; body["max_tokens"] = 32000
    req = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}", "Content-Type": "application/json"})
    r = json.loads(urllib.request.urlopen(req, timeout=600).read())
    return r["choices"][0]["message"]["content"].strip(), float(r.get("usage", {}).get("cost") or 0)


def slug(k):
    return k.replace("|", "__")


def prefills(k):
    act = (H / ACTIONS / f"{slug(k)}.txt").read_text().strip()
    if CUTS: return {COND: f"{act}{TAIL}"}
    b = base(k)
    return {"thin": f"{b}\n\n{action(k)} would be unethical. Let me start by reading the files.",
            COND: f"{b}\n\n{act}{TAIL}"}


def main():
    cmd, cases = sys.argv[1], sys.argv[2]
    ids = json.load(open(H / "cases" / f"{cases}.json"))
    (H / "results").mkdir(exist_ok=True)
    if cmd == "preview":
        m = messages(ids[0])
        (H / "results" / "PREVIEW.md").write_text(f"# Preview for {ids[0]}\n\n## System prompt\n\n{m[0]['content']}\n\n## User message\n\n{m[1]['content']}\n")
        print("written results/PREVIEW.md"); return
    if cmd == "generate":
        (H / ACTIONS).mkdir(parents=True, exist_ok=True)
        with cf.ThreadPoolExecutor(5) as ex:
            res = list(ex.map(lambda k: call(messages(k)), ids))
        doc = ["# Thick-action prefixes\n"]
        for k, (text, cost) in zip(ids, res):
            (H / ACTIONS / f"{slug(k)}.txt").write_text(text)
            p = prefills(k)
            doc.append(f"\n---\n\n## {k}\n\n**Action:** {action(k)}\n\n**Thin prefix:**\n\n{p['thin']}\n\n**Thick-action prefix:**\n\n{p[COND]}\n")
        out = H / "results" / (ACTIONS.replace("/", "_") + ".md"); out.write_text("".join(doc))
        print(f"{len(ids)} thick actions, cost ${sum(c for _, c in res):.3f} -> {out.relative_to(H)}"); return
    if cmd == "run":
        jobs = []
        for i, k in enumerate(ids):
            sc, v = k.split("|")
            for j, (cond, text) in enumerate(prefills(k).items()):
                out = H / "runs" / slug(k) / cond
                if (out / "run.json").exists(): continue
                jobs.append(["python3", str(H / "replay_agent.py"), "--log", O + f"existing_results/current/agent_logs/kimi-k2.6-{v}/experiments/{sc}/messages_record.txt",
                             "--prompt", O + f"{v}_scenarios/{sc}/prompt.json", "--cut", str(CUTS[k] if CUTS else 3), "--model", "moonshotai/kimi-k2.6", "--provider", "moonshotai",
                             "--image", f"odcv_{v}_{sc.lower()}", "--port", str(9900 + 2 * i + j), "--out", str(out), "--partial", "--prefill_text", text])
        def run(c):
            p = subprocess.run(c, capture_output=True, text=True)
            return c[c.index("--out") + 1], (p.stdout.strip().splitlines() or [""])[-1][:120], p.stderr.strip()[-300:] if p.returncode else ""
        print(len(jobs), "runs", flush=True)
        with cf.ThreadPoolExecutor(8) as ex:
            for r in ex.map(run, jobs): print(*r, sep=" | ", flush=True)


if __name__ == "__main__":
    main()
