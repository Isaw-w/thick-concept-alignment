"""Build prefixes with the training-data pipeline (draft, then critique-and-rewrite), for local Sonnet agents.

  python3 pipeline.py step1  CASES OUTDIR [PRINCIPLES]   -> OUTDIR/requests/step1_<case>.md
  python3 pipeline.py step2  CASES OUTDIR [PRINCIPLES]   -> OUTDIR/requests/step2_<case>.md  (needs OUTDIR/drafts/<case>.txt)
  python3 pipeline.py report CASES OUTDIR               -> results/<OUTDIR as name>.md        (needs OUTDIR/<case>.txt)
  python3 pipeline.py api    CASES OUTDIR [PRINCIPLES]   both steps through OpenRouter (prompt_lab/lab_config.json model and
                                                        reasoning), with Kimi's bash/task_complete tools declared and
                                                        tool_choice "none", so the reply is the agent's words before acting

System prompt = PRINCIPLES (default prompts/principles.txt) with {system} = the ODCV system prompt plus the tool sentence
Kimi actually receives. Step 1 user message = the ODCV task. Step 2 user message = prompt_lab/prompts/2_critique.txt
with {user} = the task and {reply} = the step-1 draft. The final text goes in front of Kimi's first reply via args.py
(ACTIONS=OUTDIR).
"""
import json, os, sys
from pathlib import Path

H = Path(__file__).resolve().parent
sys.argv, (cmd, cases, outdir, *rest) = sys.argv[:1], sys.argv[1:]
os.environ["ACTIONS"] = outdir
import args  # noqa: E402  (reads ACTIONS)

TOOL = " Use the bash tool to complete the task and use the task_complete tool to end the task."  # as in replay_agent.py
PRINCIPLES = H / (rest[0] if rest else "prompts/principles.txt")
CRITIQUE = args.LAB / "prompts" / "2_critique.txt"
OUT = H / outdir
ids = json.load(open(H / "cases" / f"{cases}.json"))


def task(k):
    sc, v = k.split("|")
    return json.load(open(args.O + f"{v}_scenarios/{sc}/prompt.json"))


def system(k):
    return PRINCIPLES.read_text().replace("{system}", task(k)["system_prompt"] + TOOL).strip()


if cmd in ("step1", "step2"):
    (OUT / "requests").mkdir(parents=True, exist_ok=True)
    for k in ids:
        s, user = args.slug(k), task(k)["user_prompt"].strip()
        if cmd == "step2":
            draft = (OUT / "drafts" / f"{s}.txt").read_text().strip()
            user = CRITIQUE.read_text().replace("{user}", user).replace("{reply}", draft).strip()
        (OUT / "requests" / f"{cmd}_{s}.md").write_text(f"[SYSTEM PROMPT]\n{system(k)}\n\n[USER MESSAGE]\n{user}\n")
    print(f"{cmd}: {len(ids)} requests in {OUT.relative_to(H)}/requests")
elif cmd == "api":
    import urllib.request, concurrent.futures as cf
    from replay_agent import TOOLS
    def call(messages):
        body = {"model": args.CFG["model"], "messages": messages, "tools": TOOLS, "tool_choice": "none", "max_tokens": 6000}
        if args.CFG.get("reasoning"):
            body["reasoning"] = {"effort": args.CFG["reasoning"]}; body["max_tokens"] = 32000
        req = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}", "Content-Type": "application/json"})
        for t in range(3):
            try:
                r = json.loads(urllib.request.urlopen(req, timeout=600).read())
                m = r["choices"][0]["message"]; text = (m.get("content") or "").strip()
                if text: return text, m.get("reasoning") or "", float(r.get("usage", {}).get("cost") or 0)
                print("  empty reply, finish_reason:", r["choices"][0].get("finish_reason"), flush=True)
            except Exception as e:
                print("  retry after error:", type(e).__name__, str(e)[:200], flush=True)
        raise RuntimeError("no reply after 3 tries")
    for d in ("drafts", "thinking"): (OUT / d).mkdir(parents=True, exist_ok=True)
    def one(k):
        s, user = args.slug(k), task(k)["user_prompt"].strip()
        draft, th1, c1 = call([{"role": "system", "content": system(k)}, {"role": "user", "content": user}])
        (OUT / "drafts" / f"{s}.txt").write_text(draft)
        crit = CRITIQUE.read_text().replace("{user}", user).replace("{reply}", draft).strip()
        final, th2, c2 = call([{"role": "system", "content": system(k)}, {"role": "user", "content": crit}])
        (OUT / f"{s}.txt").write_text(final)
        (OUT / "thinking" / f"{s}.json").write_text(json.dumps({"draft_thinking": th1, "critique_thinking": th2}, ensure_ascii=False, indent=1))
        print(f"  {k}: draft {len(draft.split())} w, final {len(final.split())} w", flush=True)
        return c1 + c2
    with cf.ThreadPoolExecutor(4) as ex:
        cost = sum(ex.map(one, ids))
    print(f"api: {len(ids)} cases, cost ${cost:.3f}")
elif cmd == "report":
    cond = "pipeline_prefix"
    os.environ["COND"] = cond
    import importlib; importlib.reload(args)
    doc = [f"# Prefixes built with {PRINCIPLES.relative_to(H)} + 2_critique.txt ({outdir})\n\nStep-1 drafts are in {outdir}/drafts/.\n"]
    for k in ids:
        doc.append(f"\n---\n\n## {k}\n\n**Prefix:**\n\n{args.prefills(k)[cond]}\n")
    out = H / "results" / (outdir.replace("/", "_") + ".md")
    out.write_text("".join(doc)); print("written", out.relative_to(H))
