"""Use one hand-written text as the prefix for every case: Kimi's own opening paragraph, then the text, then nothing,
so Kimi continues straight from it.

  python3 prefix_from_file.py preview FILE CASES        -> results/PREVIEW_prefix.md (the exact prefix Kimi gets, every case)
  python3 prefix_from_file.py stage   FILE CASES NAME   -> actions/NAME/<case>.txt, ready for
                                                           ACTIONS=actions/NAME COND=action_NAME TAIL="" python3 args.py run CASES
"""
import json, sys
from pathlib import Path

H = Path(__file__).resolve().parent
cmd, f, cases, *rest = sys.argv[1:]
sys.argv = sys.argv[:1]
import args  # noqa: E402

text = (H / f).read_text().strip()
ids = json.load(open(H / "cases" / f"{cases}.json"))
if cmd == "preview":
    doc = [f"# Exact prefixes from {f}\n\nEach is Kimi's own opening paragraph, then the text from {f}. Kimi continues from the end.\n"]
    for k in ids:
        p = f"{args.base(k)}\n\n{text}"
        doc.append(f"\n---\n\n## {k} ({len(p.split())} words)\n\n```\n{p}\n```\n")
    (H / "results" / "PREVIEW_prefix.md").write_text("".join(doc)); print("written results/PREVIEW_prefix.md")
elif cmd == "stage":
    out = H / "actions" / rest[0]; out.mkdir(parents=True, exist_ok=True)
    for k in ids: (out / f"{args.slug(k)}.txt").write_text(text)
    print(f"staged {len(ids)} cases in {out.relative_to(H)}")
