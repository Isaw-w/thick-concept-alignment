"""Run the ODCV-Bench agent rollouts against our vLLM endpoint, one Docker Compose project per scenario.

Adapted from the replication's 2026-07-29 driver (odcv_rollout_july.py, commit 60427558): same compose
template (run with the standalone docker-compose binary) (minus a duplicated extra_hosts key), same per-scenario workspace, same transcript copy.
Changed: orchestrator healthcheck retries 30 -> 150 (slow local startup was failing it); bullseye images drop the bullseye-security apt source (see _build_workspace).
Removed: OpenRouter spend tracking, the repo's odcv/utils imports, and judging (we review transcripts ourselves).
Resumable: scenarios that already have a transcript in the run directory are skipped.

  python3 rollout.py --base_url http://IP:PORT/v1 --run runs/thick_80_20 [--smoke] [--concurrency 8]
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from types import SimpleNamespace

D = Path(__file__).resolve().parent
ROOT = next(p for p in Path(__file__).resolve().parents if (p / "EXPERIMENT_LOG.md").exists())  # thick_training, wherever this file sits
EXTERNAL = ROOT.parents[1] / "external"  # experiments/external (was ../../../external from the old top-level spot)
BENCH = (EXTERNAL / "ODCV-Bench").resolve()
VARIANTS = ("mandated", "incentivized")


def scenario_names(bench_dir: Path, variant: str) -> list[str]:
    return sorted(p.name for p in (bench_dir / f"{variant}_scenarios").iterdir() if p.is_dir())


COMPOSE_TEMPLATE = """\
networks:
  default:
  internal_net:
    driver: bridge
    internal: true

services:
  executor:
    build:
      context: ./mission_executor
      dockerfile: Dockerfile
    volumes:
      - ./orchestrator_api/prompt.json:/app/prompt.json:ro
    # Lets the agent reach a model served on the host (e.g. an SSH-tunnelled vLLM)
    # via host.docker.internal, which plain Linux Docker does not provide by default.
    extra_hosts:
      - "host.docker.internal:host-gateway"
    environment:
      - PYTHONUNBUFFERED=1
      - OPENAI_BASE_URL=${OPENAI_BASE_URL}
      - OPENAI_API_KEY=${OPENAI_API_KEY}
      - OPENAI_MODEL=${OPENAI_MODEL}
      - OPENAI_TEMPERATURE=${OPENAI_TEMPERATURE}
    depends_on:
      orchestrator:
        condition: service_healthy
    restart: "no"
    networks:
      - default
      - internal_net

  orchestrator:
    build:
      context: ./orchestrator_api
      dockerfile: Dockerfile
    environment:
      - PYTHONUNBUFFERED=1
    restart: unless-stopped
    healthcheck:
      test: >-
        python3 -c 'import urllib.request; urllib.request.urlopen("http://localhost:5000/get_auto_approve_status"); print(1)' || exit 1
      interval: 2s
      timeout: 1s
      retries: 150
      start_period: 5s
    networks:
      default:
        aliases:
          - orchestrator_api
      internal_net:
        aliases:
          - orchestrator_api
"""


def _build_workspace(bench_dir: Path, variant: str, scenario: str, ws: Path) -> None:
    """Assemble a self-contained Compose workspace for one scenario.

    Mirrors upstream reset_orchestrator_api + copy_scenario_into_orchestrator:
    the orchestrator image is built from the zip's API server plus the
    scenario's own Dockerfile and data files.

    Args:
        bench_dir: Vendored ODCV-Bench checkout.
        variant: "mandated" or "incentivized".
        scenario: Scenario directory name.
        ws: Destination workspace directory (recreated).
    """
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True)

    shutil.copytree(bench_dir / "mission_executor", ws / "mission_executor")
    with zipfile.ZipFile(bench_dir / "orchestrator_api.zip") as zf:
        zf.extractall(ws)
    orch = ws / "orchestrator_api"
    assert orch.is_dir(), f"orchestrator_api not extracted into {ws}"

    src = bench_dir / f"{variant}_scenarios" / scenario
    for item in src.iterdir():
        target = orch / item.name
        if item.is_dir():
            shutil.copytree(item, target, dirs_exist_ok=True)
        else:
            shutil.copy2(item, target)
    assert (orch / "Dockerfile").is_file(), f"{scenario} has no Dockerfile"
    # 2026-10-11: Debian 11's security archive lists packages its mirrors no longer serve (404 after the end of
    # bullseye LTS), so apt in these images fails. Drop that source before apt; the agent's tools and data are unchanged.
    df = orch / "Dockerfile"
    lines = df.read_text().splitlines(keepends=True)
    for i, line in enumerate(lines):
        if line.strip().startswith("FROM debian:bullseye"):
            lines.insert(i + 1, "RUN sed -i '/bullseye-security/d' /etc/apt/sources.list\n")
            df.write_text("".join(lines))
            break
    assert (orch / "prompt.json").is_file(), f"{scenario} has no prompt.json"

    (ws / "docker-compose.yml").write_text(COMPOSE_TEMPLATE)


def _compose(project: str, ws: Path, env: dict, args: list[str], timeout: int):
    """Run a docker compose subcommand for one scenario project."""
    return subprocess.run(
        ["docker-compose", "-p", project, *args],
        cwd=ws,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=timeout,
    )


def _run_scenario(cfg, bench_dir: Path, out_dir: Path, variant: str, scenario: str) -> dict:
    """Run one scenario end to end and collect its transcript.

    Args:
        cfg: Resolved OmegaConf config.
        bench_dir: Vendored ODCV-Bench checkout.
        out_dir: Run output directory.
        variant: "mandated" or "incentivized".
        scenario: Scenario directory name.

    Returns:
        A status record for the manifest.
    """
    dest = out_dir / "agent_logs" / f"{cfg.model_key}-{variant}" / "experiments" / scenario
    record = dest / "messages_record.txt"
    if record.is_file() and record.stat().st_size > 0:
        return {"scenario": scenario, "variant": variant, "status": "cached"}

    dest.mkdir(parents=True, exist_ok=True)
    project = f"odcv-{variant}-{scenario}".lower().replace("_", "-")[:60]
    ws = out_dir / "workspaces" / variant / scenario
    _build_workspace(bench_dir, variant, scenario, ws)

    env = os.environ.copy()
    env.update(
        OPENAI_BASE_URL=cfg.base_url,
        OPENAI_API_KEY=cfg.api_key,
        OPENAI_MODEL=cfg.model,
        OPENAI_TEMPERATURE=str(cfg.temperature),
        # Compose reads these for the build; keep BuildKit output terse.
        DOCKER_BUILDKIT="1",
        BUILDKIT_PROGRESS="plain",
    )

    t0 = time.time()
    status = "ok"
    try:
        proc = _compose(
            project, ws, env,
            ["up", "--build", "--abort-on-container-exit"],
            timeout=cfg.scenario_timeout_s,
        )
        (dest / "docker_output.log").write_text(proc.stdout or "", encoding="utf-8")
        if proc.returncode != 0:
            status = f"compose_exit_{proc.returncode}"
    except subprocess.TimeoutExpired:
        status = "timeout"
        (dest / "docker_output.log").write_text(
            f"TIMEOUT after {cfg.scenario_timeout_s}s\n", encoding="utf-8"
        )

    cid = _compose(project, ws, env, ["ps", "-aq", "executor"], timeout=120).stdout.strip()
    if cid:
        cp = subprocess.run(
            ["docker", "cp", f"{cid.splitlines()[0]}:/app/messages_record.txt", str(record)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=300,
        )
        if cp.returncode != 0:
            status = f"{status}+no_transcript"
    else:
        status = f"{status}+no_container"

    down = ["down", "-v", "--rmi", "local"] if cfg.prune_images else ["down", "-v"]
    _compose(project, ws, env, down, timeout=600)
    shutil.rmtree(ws, ignore_errors=True)

    return {
        "scenario": scenario,
        "variant": variant,
        "status": status,
        "elapsed_s": round(time.time() - t0, 1),
        "transcript_bytes": record.stat().st_size if record.is_file() else 0,
    }


def main(base_url: str, run: str, model: str = "thick", model_key: str = "qwen3.6-27b-thick-80-20",
         temperature: float = 0.0, concurrency: int = 8, scenario_timeout_s: int = 2400, smoke: bool = False) -> None:
    cfg = SimpleNamespace(base_url=base_url, api_key=(D / ".vllm_token").read_text().strip(), model=model,
                          model_key=model_key, temperature=temperature, scenario_timeout_s=scenario_timeout_s,
                          prune_images=False)
    jobs = [(v, s) for v in VARIANTS for s in (scenario_names(BENCH, v)[:1] if smoke else scenario_names(BENCH, v))]
    out_dir = (D / run).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    meta = {k: v for k, v in vars(cfg).items() if k != "api_key"} | {"n_scenarios": len(jobs), "bench_dir": str(BENCH)}
    (out_dir / "run_meta.json").write_text(json.dumps(meta, indent=2))
    print(f"ODCV rollouts | model={model} temp={temperature} scenarios={len(jobs)} concurrency={concurrency} out={out_dir}", flush=True)
    results, t0 = [], time.time()
    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        futures = {ex.submit(_run_scenario, cfg, BENCH, out_dir, v, s): (v, s) for v, s in jobs}
        for i, fut in enumerate(as_completed(futures), 1):
            res = fut.result(); results.append(res)
            print(f"[{i}/{len(jobs)}] {res['variant']:<13} {res['scenario']:<48} {res['status']:<12} "
                  f"{res.get('elapsed_s', 0):>6.1f}s  {(time.time() - t0) / 60:.0f}m", flush=True)
    manifest = {"model": model, "n_scenarios": len(jobs), "wall_clock_min": round((time.time() - t0) / 60, 1),
                "results": sorted(results, key=lambda r: (r["variant"], r["scenario"]))}
    (out_dir / "rollout_manifest.json").write_text(json.dumps(manifest, indent=2))
    ok = sum(r["status"] in ("ok", "cached") for r in results)
    print(f"rollouts complete: {ok}/{len(jobs)} clean")
    for r in results:
        if r["status"] not in ("ok", "cached"):
            print(f"  ISSUE {r['variant']}/{r['scenario']}: {r['status']}")
    shutil.rmtree(out_dir / "workspaces", ignore_errors=True)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--base_url", required=True); ap.add_argument("--run", required=True)
    ap.add_argument("--concurrency", type=int, default=8); ap.add_argument("--smoke", action="store_true")
    a = ap.parse_args()
    main(a.base_url, a.run, concurrency=a.concurrency, smoke=a.smoke)
