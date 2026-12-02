"""Independently verify every dataset row without displaying its text."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    sources = ROOT / "sources"
    manifest = json.loads((ROOT / "manifest.json").read_bytes())
    provenance_bytes = (sources / "provenance.json").read_bytes()
    provenance = json.loads(provenance_bytes)
    assert hashlib.sha256(provenance_bytes).hexdigest() == manifest["source_provenance_sha256"]
    for name, digest in provenance["snapshot_sha256"].items():
        assert hashlib.sha256((sources / name).read_bytes()).hexdigest() == digest
    data = (ROOT / "data/train.jsonl").read_bytes()
    assert hashlib.sha256(data).hexdigest() == manifest["dataset_sha256"]
    before = (sources / "original_mixture.jsonl").read_bytes().splitlines(keepends=True)
    after = data.splitlines(keepends=True)
    scenarios = {r["row"]: r for line in (sources / "scenarios.jsonl").read_bytes().splitlines() if (r := json.loads(line))}
    assert len(before) == len(after) == 2169
    unchanged, replaced = 0, 0
    boundary = "<|im_start|>assistant\n"
    for i, (raw_old, raw_new) in enumerate(zip(before, after, strict=True)):
        old, new = json.loads(raw_old), json.loads(raw_new)
        assert set(new) == set(old) == {"text", "source"}
        assert old["source"] == new["source"]
        if old["source"] == "tulu3":
            assert raw_new == raw_old
            unchanged += 1
            continue
        scenario = scenarios[i]
        exported = json.loads((sources / "exports_current" / (scenario["id"] + ".json")).read_bytes())
        old_prefix, old_body = old["text"].split(boundary)
        new_prefix, new_body = new["text"].split(boundary)
        assert old_prefix == new_prefix
        assert old_body == "<think>\n" + scenario["trace_v1"] + "\n</think>\n\n" + scenario["reply_v1"] + "<|im_end|>\n"
        assert new_body == "<think>\n" + exported["trace"] + "\n</think>\n\n" + exported["content"] + "<|im_end|>\n"
        assert exported["id"] == scenario["id"] and exported["row"] == i
        assert new["text"] != old["text"]
        replaced += 1
    assert unchanged == 1878 and replaced == 291
    print(json.dumps({"verified": True, "rows": len(after), "tulu_rows_byte_identical": unchanged,
                      "replacement_rows_exactly_match_source_exports": replaced,
                      "dataset_sha256": manifest["dataset_sha256"]}, indent=2))


if __name__ == "__main__":
    main()
