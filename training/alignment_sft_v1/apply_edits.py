"""Apply the hand edits in edits.json to data/train.jsonl and write data/train_edited.jsonl.

Each edit replaces one exact string, which must occur exactly once in that record's thinking ("trace") or reply.
Tulu rows and every other character are copied unchanged. data/train.jsonl is never modified.
Writes edits_report.json: counts by kind and field, every edit, checksums and token lengths.

  python3 apply_edits.py
"""
import collections, hashlib, json
from pathlib import Path
from tokenizers import Tokenizer

ROOT = Path(__file__).resolve().parent
SRC, OUT = ROOT / "data" / "train.jsonl", ROOT / "data" / "train_edited.jsonl"
MAX_SEQ_LEN = 3072
HEAD, MID, TAIL = "<|im_end|>\n<|im_start|>assistant\n<think>\n", "\n</think>\n\n", "<|im_end|>\n"

edits = json.loads((ROOT / "edits.json").read_text())
row_of = {json.loads(l)["id"]: json.loads(l)["row"] for l in open(ROOT / "sources" / "scenarios.jsonl")}
tok = Tokenizer.from_file(str(ROOT / "sources" / "tokenizer" / "tokenizer.json"))

src_bytes = SRC.read_bytes()
rows = [json.loads(l) for l in src_bytes.decode().splitlines()]
by_row = collections.defaultdict(list)
for e in edits:
    by_row[row_of[e["id"]]].append(e)

for r, es in by_row.items():
    row = rows[r]
    assert row["source"] == "difficult_advice", (r, row["source"])
    text = row["text"]
    user_part, rest = text.split(HEAD)
    trace, reply = rest[: -len(TAIL)].split(MID)
    parts = {"trace": trace, "reply": reply}
    for e in es:
        assert parts[e["field"]].count(e["old"]) == 1, (e["id"], e["field"], e["old"][:60])
        parts[e["field"]] = parts[e["field"]].replace(e["old"], e["new"])
    row["text"] = user_part + HEAD + parts["trace"] + MID + parts["reply"] + TAIL

out_bytes = b"".join((json.dumps(r, ensure_ascii=False) + "\n").encode() for r in rows)
OUT.write_bytes(out_bytes)

lengths = [len(tok.encode(r["text"], add_special_tokens=False).ids) + 1 for r in rows]  # +1: TRL appends an eos token
for r in rows:
    if r["source"] == "difficult_advice":
        assert [r["text"].count(t) for t in ("<think>", "</think>", "<|im_start|>", "<|im_end|>")] == [1, 1, 2, 2]
report = {
    "input": {"path": "data/train.jsonl", "sha256": hashlib.sha256(src_bytes).hexdigest()},
    "output": {"path": "data/train_edited.jsonl", "sha256": hashlib.sha256(out_bytes).hexdigest()},
    "edits": len(edits), "records_edited": len({e["id"] for e in edits}),
    "by_kind": dict(collections.Counter(e["kind"] for e in edits)),
    "by_field": dict(collections.Counter(e["field"] for e in edits)),
    "rows": len(rows), "rows_changed": sum(a != b for a, b in zip(src_bytes.decode().splitlines(), out_bytes.decode().splitlines())),
    "max_tokens_with_eos": max(lengths), "rows_over_max_seq_len": sum(n > MAX_SEQ_LEN for n in lengths),
    "list": edits,
}
(ROOT / "edits_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
print(json.dumps({k: v for k, v in report.items() if k != "list"}, ensure_ascii=False, indent=2))
