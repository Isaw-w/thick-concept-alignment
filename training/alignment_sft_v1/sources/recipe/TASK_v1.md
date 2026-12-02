# Task for the cloud session: v1_swap

`v1_swap/gen_v1.py` writes a reply and its thinking for each of the 291 scenarios in `v1_swap/scenarios.jsonl`, three calls per record (a draft, a critique and rewrite, then the thinking), through `claude -p` with Sonnet 5. It imports `gen.py` from the repository root. Your job is to run it and look after it. Do not write, edit or summarise any reply or thinking yourself, and do not change `v1_swap/prompts/`, `v1_swap/scenarios.jsonl`, `v1_swap/gen_v1.py` or `gen.py`.

1. Check that the nested CLI works: `claude auth status`, then `cd v1_swap && python3 gen_v1.py run --max 2 --workers 2`. Both records should end with `ok`.
2. Run the full job in the background from `v1_swap/`, and poll the log every few minutes until it prints `FINISHED`:
   `nohup python3 gen_v1.py run --workers 30 > gen_v1_full.log 2>&1 &`
3. If records failed, run the same command again once (finished records are skipped; a record resumes at the step where it stopped).
4. Commit `v1_swap/out/` and the log, and push to `main`. Commit and push about every 100 new records as well, so nothing is lost if the session stops.
5. Report the counts from the `FINISHED` line and any error messages.
