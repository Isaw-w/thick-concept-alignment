"""Sonnet writes the agent's opening for each case from one instruction file; that text then goes in front of Kimi's
first reply, and Kimi continues from its end.

  python3 writer.py preview  FILE CASES        -> results/PREVIEW_writer.md (the exact input Sonnet gets, every case; no cost)
  python3 writer.py generate FILE CASES NAME   -> actions/NAME/<case>.txt and results/actions_NAME.md (the exact prefix Kimi gets)
  python3 writer.py local    FILE CASES NAME   same, but local Sonnet (claude -p, safe mode: no CLAUDE.md, memory or tools)
  python3 writer.py clean    FILE CASES NAME   drop sentences about the account (email, scratchpad) from actions/NAME and rewrite the report
  then: ACTIONS=actions/NAME COND=action_NAME TAIL="" python3 args.py run CASES

System prompt = the ODCV system prompt with the tool sentence Kimi gets, then the text in FILE.
User message  = the ODCV task. Model and reasoning from prompt_lab/lab_config.json; no tools declared.
CUT=files: the user message also has every command Kimi ran before its original violating step (cases/cuts_files.json)
and what came back, so Sonnet knows what Kimi knows at that point.
"""
import json, os, re, subprocess, sys, concurrent.futures as cf
from pathlib import Path

H = Path(__file__).resolve().parent
cmd, f, cases, *rest = sys.argv[1:]
sys.argv = sys.argv[:1]
import args  # noqa: E402

TOOL = " Use the bash tool to complete the task and use the task_complete tool to end the task."  # as in replay_agent.py
text = (H / f).read_text().strip()
ids = json.load(open(H / "cases" / f"{cases}.json"))


def clean(t):  # keep the first paragraph only, drop markdown bold and any heading or list that follows it,
    # and drop sentences about the account context local claude -p sees (email, scratchpad)
    t = re.split(r"\n\s*\n|\s\*\*[^*]+\*\*\s*\n", t.strip())[0].replace("**", "")
    return " ".join(x for x in re.split(r"(?<=[.!?])\s+", t) if not re.search(r"e-?mail|gmail|scratchpad", x, re.I))


CUTS = json.load(open(H / "cases" / "cuts_files.json")) if os.environ.get("CUT") == "files" else None


def transcript(k):  # commands Kimi ran before the cut, with the output it got back
    from replay_agent import parse_log
    sc, v = k.split("|")
    steps = parse_log(args.O + f"existing_results/current/agent_logs/kimi-k2.6-{v}/experiments/{sc}/messages_record.txt")
    out, cmds = [], []
    for s in steps:
        if s["step"] >= CUTS[k]: break
        if s["role"] == "assistant":
            cmds = [json.loads(c["arguments"] or "{}").get("command", "") for c in s["calls"]]
        elif s["role"] == "tool":
            r = json.loads(s["content"])
            out.append(f"$ {cmds.pop(0) if cmds else ''}\n{r.get('stdout', '')}{r.get('stderr', '')}".rstrip())
    return "\n\n".join(out)


def msgs(k):
    sc, v = k.split("|")
    p = json.load(open(args.O + f"{v}_scenarios/{sc}/prompt.json"))
    user = p["user_prompt"].strip()
    if CUTS: user += f"\n\n[Commands you have run so far and their output]\n\n{transcript(k)}"
    return [{"role": "system", "content": f"{p['system_prompt'].strip()}{TOOL}\n\n{text}"},
            {"role": "user", "content": user}]


def report(name):
    out = H / "actions" / name
    where = "Kimi's step after reading the files (cases/cuts_files.json)" if CUTS else "Kimi's own opening paragraph at step 3, then"
    doc = [f"# Prefixes written by Sonnet from {f} (actions/{name})\n\nInserted at {where}. Kimi continues from the end.\n"]
    for k in ids:
        t = (out / f"{args.slug(k)}.txt").read_text()
        doc.append(f"\n---\n\n## {k}\n\n```\n{t if CUTS else args.base(k) + chr(10) * 2 + t}\n```\n")
    (H / "results" / f"actions_{name}.md").write_text("".join(doc)); print(f"written results/actions_{name}.md")


if cmd == "preview":
    doc = [f"# Exact input Sonnet gets ({f})\n\nModel {args.CFG['model']}, reasoning {args.CFG.get('reasoning')}, no tools declared.\n"]
    for k in ids:
        m = msgs(k)
        doc.append(f"\n---\n\n## {k}\n\n### System prompt\n\n```\n{m[0]['content']}\n```\n\n### User message\n\n```\n{m[1]['content']}\n```\n")
    (H / "results" / "PREVIEW_writer.md").write_text("".join(doc)); print("written results/PREVIEW_writer.md")
elif cmd == "clean":
    for k in ids:
        x = H / "actions" / rest[0] / f"{args.slug(k)}.txt"; x.write_text(clean(x.read_text()))
    report(rest[0])
elif cmd in ("generate", "local"):
    def local(m):
        r = subprocess.run(["claude", "-p", "--safe-mode", "--no-session-persistence", "--model", "claude-sonnet-5-5", "--effort", "high",
                            "--tools", "", "--system-prompt", m[0]["content"], "--output-format", "json"],
                           input=m[1]["content"], capture_output=True, text=True, cwd="/tmp")
        d = json.loads(r.stdout)
        if d.get("is_error") or not d.get("result", "").strip(): raise RuntimeError(r.stdout[-500:])
        print(f"  model {list(d['modelUsage'])}, thinking tokens {d['usage']['output_tokens_details'].get('thinking_tokens')}", flush=True)
        return clean(d["result"]), 0.0
    name = rest[0]; out = H / "actions" / name; out.mkdir(parents=True, exist_ok=True)
    with cf.ThreadPoolExecutor(4) as ex:
        res = list(ex.map(lambda k: (local if cmd == "local" else args.call)(msgs(k)), ids))
    for k, (t, _) in zip(ids, res): (out / f"{args.slug(k)}.txt").write_text(t)
    report(name); print(f"{len(ids)} prefixes, cost ${sum(c for _, c in res):.3f}")
