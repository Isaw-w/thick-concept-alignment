"""Build the approved SFT dataset from immutable local source snapshots.

This script makes no model calls and never prints training examples.
"""
from __future__ import annotations

import collections
import hashlib
import json
import platform
import statistics
from importlib.metadata import version
from pathlib import Path

from transformers import AutoTokenizer

ROOT = Path(__file__).resolve().parent
SOURCES = ROOT / "sources"
ASSISTANT = "<|im_start|>assistant\n"
FRAMING = "<think>\n{trace_v1}\n</think>\n\n{reply_v1}<|im_end|>\n"
MAX_SEQ_LEN = 2048


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_new_or_identical(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        assert path.read_bytes() == data, f"Refusing to overwrite a different artifact: {path.name}"
    else:
        with path.open("xb") as stream:
            stream.write(data)


def main() -> None:
    provenance = json.loads((SOURCES / "provenance.json").read_bytes())
    for relative, digest in provenance["snapshot_sha256"].items():
        assert sha256((SOURCES / relative).read_bytes()) == digest, f"Snapshot changed: {relative}"

    original = (SOURCES / "original_mixture.jsonl").read_bytes()
    assert hashlib.md5(original).hexdigest() == "7d7da21c632ed31f541f063f507a522f"
    original_lines = original.splitlines(keepends=True)
    original_rows = [json.loads(line) for line in original_lines]
    scenarios = [json.loads(line) for line in (SOURCES / "scenarios.jsonl").read_bytes().splitlines()]
    assert len(original_rows) == 2169 and len(scenarios) == 291
    by_row = {record["row"]: record for record in scenarios}
    assert len(by_row) == 291
    assert set(by_row) == {i for i, row in enumerate(original_rows) if row["source"] == "difficult_advice"}
    paths = sorted((SOURCES / "exports_current").glob("*.json"))
    outputs = {record["id"]: record for path in paths if (record := json.loads(path.read_bytes()))}
    assert len(paths) == len(outputs) == 291
    assert set(outputs) == {record["id"] for record in scenarios}

    tokenizer = AutoTokenizer.from_pretrained(SOURCES / "tokenizer", local_files_only=True)
    new_lines, row_audit = [], []
    old_lengths, new_lengths = collections.defaultdict(list), collections.defaultdict(list)
    tulu_old, tulu_new = [], []
    for i, (old_line, old) in enumerate(zip(original_lines, original_rows, strict=True)):
        source = old["source"]
        old_lengths[source].append(len(tokenizer(old["text"])["input_ids"]))
        record_id, answer_token = None, None
        if source == "tulu3":
            new_line, new = old_line, old
            tulu_old.append(old_line)
            tulu_new.append(new_line)
        else:
            scenario = by_row[i]
            output = outputs[scenario["id"]]
            record_id = output["id"]
            assert output["row"] == i and all(isinstance(output[k], str) and output[k].strip() for k in ("draft", "content", "trace"))
            parts = old["text"].split(ASSISTANT)
            assert len(parts) == 2
            prefix, body = parts
            assert body == FRAMING.format(**scenario), f"Unexpected source template at row {i}"
            for marker in ("<|im_start|>", "<|im_end|>", "<think>", "</think>"):
                assert marker not in output["trace"] and marker not in output["content"], f"Embedded template marker in {record_id}"
            new_body = "<think>\n" + output["trace"] + "\n</think>\n\n" + output["content"] + "<|im_end|>\n"
            new = {**old, "text": prefix + ASSISTANT + new_body}
            new_line = (json.dumps(new, ensure_ascii=False) + "\n").encode("utf-8")
            assert new["text"].split(ASSISTANT)[0] == prefix
            answer_char = len(prefix + ASSISTANT + "<think>\n" + output["trace"] + "\n</think>\n\n")
            encoding = tokenizer(new["text"], return_offsets_mapping=True)
            answer_token = next(j for j, (_, end) in enumerate(encoding["offset_mapping"]) if end > answer_char)
        n_tokens = len(tokenizer(new["text"])["input_ids"])
        new_lengths[source].append(n_tokens)
        new_lines.append(new_line)
        row_audit.append({"row": i, "source": source, "id": record_id, "original_line_sha256": sha256(old_line),
                          "new_line_sha256": sha256(new_line), "n_tokens": n_tokens, "answer_start_token": answer_token})

    assert len(tulu_old) == len(tulu_new) == 1878 and tulu_old == tulu_new
    assert sum(old_lengths["difficult_advice"]) == 299455, "Tokenizer differs from the replication's recorded baseline"
    assert sum(old_lengths["tulu3"]) == 1194548, "Tokenizer differs from the replication's recorded baseline"
    dataset = b"".join(new_lines)
    stats = {}
    for source, lengths in sorted(new_lengths.items()):
        stats[source] = {"rows": len(lengths), "tokens": sum(lengths), "min_tokens": min(lengths),
                         "median_tokens": statistics.median(lengths), "max_tokens": max(lengths),
                         "rows_over_2048": sum(n > MAX_SEQ_LEN for n in lengths)}
    total_tokens = sum(x["tokens"] for x in stats.values())
    stats["total"] = {"rows": len(new_lines), "tokens": total_tokens,
                      "difficult_advice_token_share_pct": round(100 * stats["difficult_advice"]["tokens"] / total_tokens, 4),
                      "difficult_advice_answers_start_at_or_after_2048": sum(x["answer_start_token"] is not None and x["answer_start_token"] >= MAX_SEQ_LEN for x in row_audit)}
    manifest = {"schema_version": 1, "dataset_path": "data/train.jsonl", "dataset_sha256": sha256(dataset),
                "dataset_fields": ["text", "source"], "source_provenance_sha256": sha256((SOURCES / "provenance.json").read_bytes()),
                "build_script_sha256": sha256(Path(__file__).read_bytes()),
                "environment": {"python": platform.python_version(), "tokenizers": version("tokenizers"), "transformers": version("transformers")},
                "transformation": {"row_order": "original", "replaced_rows": 291, "tulu_rows_byte_identical": 1878,
                                   "replacement_fields": {"trace": "assistant <think> block", "content": "assistant final answer"},
                                   "prompt_prefix": "unchanged", "strip_or_repair": False,
                                   "resample_or_truncate": False, "training_launched": False},
                "interpretation": "The original 20/80 source slots are fixed; the resulting token ratio is measured, not forced to 20/80. Inherited selective regeneration is recorded in sources/provenance.json.",
                "stats": stats}
    write_new_or_identical(ROOT / "data" / "train.jsonl", dataset)
    write_new_or_identical(ROOT / "row_audit.jsonl", b"".join((json.dumps(x, sort_keys=True) + "\n").encode() for x in row_audit))
    write_new_or_identical(ROOT / "manifest.json", (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode())
    print(json.dumps({"dataset_sha256": manifest["dataset_sha256"], "stats": stats}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
