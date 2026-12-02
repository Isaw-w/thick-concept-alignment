"""Serve Qwen3.6-27B + the thick LoRA with vLLM on one RunPod GPU, for the local ODCV rollouts.

The pod carries no credentials: SSH with ~/.ssh/id_ed25519, and vLLM on a public TCP port
protected by a random API key kept in odcv_eval/.vllm_token. Serving flags follow the
replication's 2026-07-29 ODCV run (FP8, max-model-len 131072, max-num-seqs 32, qwen3_xml tools).
RUNPOD_KEY_VAR names the env var holding the RunPod key (default RUNPOD_API_KEY).

  python3 eval_pod.py up [--cloud COMMUNITY|SECURE]   create the pod; id in pod_state.json
  python3 eval_pod.py setup     upload the adapter, install vLLM, download the model, start serving
  python3 eval_pod.py status    pod state, cost so far, last server log lines, health
  python3 eval_pod.py url       print the OpenAI base URL for the rollouts
  python3 eval_pod.py down      terminate the pod
"""
import json, os, secrets, subprocess, sys, time, urllib.request
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = next(p for p in Path(__file__).resolve().parents if (p / "EXPERIMENT_LOG.md").exists())  # thick_training, wherever this file sits
STATE, TOKEN = D / "pod_state.json", D / ".vllm_token"
ADAPTER = ROOT / "training" / "alignment_sft_v1/output/pull_20261010_233702/output/train_lora_qwen36_thick/20261010_135959/adapter"
REST = "https://rest.runpod.io/v1"
# FP8-native cards with >= 80 GB; RunPod takes the first available. Community prices 2026-10-11: $2.69 / $2.59 / $1.99 / $1.69.
GPUS = ["NVIDIA H100 80GB HBM3", "NVIDIA H100 NVL", "NVIDIA H100 PCIe", "NVIDIA RTX PRO 6000 Blackwell Server Edition"]
IMAGE = "runpod/pytorch:0.7.0-dev-cu1281-torch271-ubuntu2204"
SSH_OPTS = ["-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=20", "-o", "ServerAliveInterval=30"]
SERVE = ("python3 -m vllm.entrypoints.openai.api_server --model Qwen/Qwen3.6-27B --served-model-name base "
         "--quantization fp8 --max-model-len 131072 --max-num-seqs 32 --gpu-memory-utilization 0.94 "
         "--enable-auto-tool-choice --tool-call-parser qwen3_xml "
         "--enable-lora --max-lora-rank 32 --lora-modules thick=/workspace/adapter "
         "--host 0.0.0.0 --port 8000 --api-key {token}")


def call(method, path, body=None):
    key = os.environ[os.environ.get("RUNPOD_KEY_VAR", "RUNPOD_API_KEY")]
    req = urllib.request.Request(f"{REST}{path}", method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                          "User-Agent": "curl/8.7.1"})  # Cloudflare 1010 blocks Python-urllib
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
    return json.loads(data) if data else {}


def state():
    return json.loads(STATE.read_text())


def ports(wait_s=0):
    deadline = time.time() + wait_s
    while True:
        info = call("GET", f"/pods/{state()['pod']}")
        m = info.get("portMappings") or {}
        if info.get("publicIp") and "22" in m and "8000" in m:
            return info["publicIp"], str(m["22"]), str(m["8000"])
        if time.time() > deadline:
            sys.exit(f"ports not mapped yet (status {info.get('desiredStatus')})")
        time.sleep(20)


def ssh(cmd, capture=False):
    ip, p22, _ = ports()
    r = subprocess.run(["ssh", *SSH_OPTS, "-p", p22, f"root@{ip}", cmd], capture_output=capture, text=True)
    return r.stdout if capture else r.returncode


def up(cloud="COMMUNITY"):
    key = Path("~/.ssh/id_ed25519.pub").expanduser().read_text().strip()
    pod = call("POST", "/pods", {"name": "thick-odcv-serve", "imageName": IMAGE, "gpuTypeIds": GPUS, "gpuTypePriority": "availability", "gpuCount": 1,
                                 "containerDiskInGb": 150, "volumeInGb": 0, "ports": ["22/tcp", "8000/tcp"],
                                 "cloudType": cloud, "env": {"PUBLIC_KEY": key}})
    STATE.write_text(json.dumps({"pod": pod["id"], "cost_per_hr": pod.get("costPerHr"), "started": time.time(),
                                 "key_var": os.environ.get("RUNPOD_KEY_VAR", "RUNPOD_API_KEY")}, indent=2))
    if not TOKEN.exists():
        TOKEN.write_text(secrets.token_urlsafe(32))
    print("pod:", pod["id"], "| gpu:", (pod.get("machine") or {}).get("gpuTypeId") or pod.get("gpu"), "| cost/hr:", pod.get("costPerHr"))


def setup():
    ip, p22, _ = ports(wait_s=900)
    for _ in range(30):  # sshd can lag the port mapping
        if ssh("mkdir -p /workspace/adapter") == 0:
            break
        time.sleep(20)
    for f in ADAPTER.iterdir():
        subprocess.run(["scp", *SSH_OPTS, "-P", p22, str(f), f"root@{ip}:/workspace/adapter/{f.name}"], check=True)
    serve = SERVE.format(token=TOKEN.read_text().strip())
    # 2026-10-11 fixes, all needed on RunPod's driver-570 hosts: the PyPI vLLM wheel pulls a CUDA 13 torch (driver too
    # old) -> use the cu129 torch and vLLM builds; the image has no nvcc for FlashInfer JIT -> apt cuda-nvcc-12-8; use
    # PyTorch sampling (temperature-0 ODCV makes the sampler irrelevant; AM samples at 1.0 either way).
    script = (
        "#!/bin/bash\ncd /workspace\nexport HF_HOME=/workspace/hf\n"
        "python3 -m pip install -q torch==2.11.0 torchvision==0.26.0 torchaudio==2.11.0 --index-url https://download.pytorch.org/whl/cu129 > pip.log 2>&1\n"
        "python3 -m pip install -q https://github.com/vllm-project/vllm/releases/download/v0.26.0/vllm-0.26.0+cu129-cp38-abi3-manylinux_2_28_x86_64.whl --extra-index-url https://download.pytorch.org/whl/cu129 >> pip.log 2>&1\n"
        "python3 -m pip uninstall -y torchcodec >> pip.log 2>&1\necho PIP_DONE $? >> pip.log\n"
        "(apt-get update -qq && apt-get install -y -qq cuda-nvcc-12-8 cuda-cudart-dev-12-8 cuda-cccl-12-8 libcurand-dev-12-8 cuda-nvrtc-dev-12-8) > apt.log 2>&1\n"
        "hf download Qwen/Qwen3.6-27B > dl.log 2>&1; echo DL_DONE $? >> dl.log\n"
        "export CUDA_HOME=/usr/local/cuda-12.8 PATH=/usr/local/cuda-12.8/bin:$PATH VLLM_USE_FLASHINFER_SAMPLER=0\n"
        f"nohup {serve} > vllm.log 2>&1 &\necho SERVE_STARTED >> pip.log\n")
    local = D / ".serve.sh"
    local.write_text(script)
    subprocess.run(["scp", *SSH_OPTS, "-P", p22, str(local), f"root@{ip}:/workspace/serve.sh"], check=True)
    local.unlink()
    ssh("nohup bash /workspace/serve.sh > /workspace/serve.out 2>&1 < /dev/null & echo started")


def url():
    ip, _, p8000 = ports()
    print(f"http://{ip}:{p8000}/v1")


def status():
    s = state(); h = (time.time() - s["started"]) / 3600
    info = call("GET", f"/pods/{s['pod']}")
    print(f"status {info.get('desiredStatus')} | {h:.2f} h | ~${h * (s['cost_per_hr'] or 0):.2f}")
    print(ssh("tail -n 1 /workspace/pip.log /workspace/dl.log 2>/dev/null; tail -n 3 /workspace/vllm.log 2>/dev/null", capture=True))
    try:
        ip, _, p8000 = ports()
        req = urllib.request.Request(f"http://{ip}:{p8000}/v1/models", headers={"Authorization": f"Bearer {TOKEN.read_text().strip()}"})
        with urllib.request.urlopen(req, timeout=15) as r:
            print("models:", [m["id"] for m in json.loads(r.read())["data"]])
    except Exception as e:  # noqa: BLE001 - not up yet
        print("server not answering yet:", type(e).__name__)


def down():
    call("DELETE", f"/pods/{state()['pod']}")
    print("terminated", state()["pod"])


if __name__ == "__main__":
    cmd, *args = sys.argv[1:]
    kw = {"cloud": args[args.index("--cloud") + 1]} if "--cloud" in args else {}
    {"up": up, "setup": setup, "status": status, "url": url, "down": down}[cmd](**kw)
