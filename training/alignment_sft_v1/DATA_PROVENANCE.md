# Data provenance and experimental interpretation

The supplied exports contain a separately generated rationale in the existing `trace` field and a final answer in `content`. These are rendered using the original model template, including its required `<think>` delimiters. These are generated training targets, not a claim about a model's private internal reasoning. Their labels and provenance are retained accurately.

Before this packaging work, a Claude Code session selectively regenerated the second and third generation steps for 13 examples. `sources/exports_initial/` preserves the committed exports; `sources/exports_current/` preserves the supplied working-tree versions used here. Their differences and the identifying log references are recorded in `sources/provenance.json`. This dataset is not an untouched first-pass autonomous generation result.

No target is repaired, shortened or regenerated during this build. Existing upstream preprocessing is documented by the unmodified recipe snapshot. Prompt snapshots are preserved verbatim. Existing evaluation data is not added.

The original 20/80 experiment fixes the source slots here, not the token ratio after replacement. Consult the measured share and the counts exceeding 2,048 tokens in `manifest.json` before training. No training or GPU launch is performed by this project.

For this build, difficult-advice contributes 577,168 of 1,771,716 tokens (32.5768%). Its median length is 1,972 tokens; 105 of its 291 rows exceed 2,048 tokens, with a maximum of 2,723. All final answers begin before token 2,048, but training with the original sequence limit would truncate 105 examples. The source data is preserved in full; choosing a different training limit or changing the source mixture is a separate experimental decision.

## Tokenizer validation

The baseline was checked using Transformers 5.14.1's tokenizer loader: 299,455 difficult-advice tokens and 1,194,548 Tulu3 tokens, exactly matching the published mixture statistics. The standalone tokenizers backend does not fully apply this model's tokenizer configuration and is not used for the reported counts.
