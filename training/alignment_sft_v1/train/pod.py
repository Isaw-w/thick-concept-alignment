"""Run the thick 80:20 LoRA training on one RunPod H100 over SSH, then pull the adapter back and terminate.

Pattern from the replication's scripts/gpu/runpod_train.py and runpod.py (train_up): an official
RunPod image with PUBLIC_KEY set starts sshd; no credentials go to the pod. Needs the API key in the
environment (source ~/.zshrc; RUNPOD_KEY_VAR names the variable, default RUNPOD_API_KEY) and
~/.ssh/id_ed25519. The pod runs train/run_all.sh (setup, smoke test, full run) under nohup.

  python3 train/pod.py up [--cloud SECURE|COMMUNITY]   create the pod; id saved to train/pod_state.json
  python3 train/pod.py launch      wait for SSH, upload files, start run_all.sh on the pod
  python3 train/pod.py progress    stage, elapsed time, cost so far, last log lines
  python3 train/pod.py finish      poll until DONE or *_FAILED, pull everything, terminate the pod
  python3 train/pod.py pull        copy output/ and logs back to output/pull_<time>/
  python3 train/pod.py down        terminate the pod (billing stops only after this)
Run from alignment_sft_v1/.
"""
import json, os, subprocess, sys, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / "train" / "pod_state.json"
REST = "https://rest.runpod.io/v1"
GPU = "NVIDIA H100 80GB HBM3"
IMAGE = "runpod/pytorch:0.7.0-dev-cu1281-torch271-ubuntu2204"
FILES = ["data/train_edited.jsonl", "data/smoke_longest8.jsonl", "train_lora_qwen36_thick.yaml",
         "train/train_lora.py", "train/smoke.yaml", "train/run_all.sh"]
SSH_OPTS = ["-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=20", "-o", "ServerAliveInterval=30"]


def call(method, path, body=None):
    key = os.environ[os.environ.get("RUNPOD_KEY_VAR", "RUNPOD_API_KEY")]
    req = urllib.request.Request(f"{REST}{path}", method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "curl/8.7.1"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
    return json.loads(data) if data else {}


def state():
    return json.loads(STATE.read_text())


def ssh_target(wait_s=0):
    pod, deadline = state()["pod"], time.time() + wait_s
    while True:
        info = call("GET", f"/pods/{pod}")
        m = info.get("portMappings") or {}
        port = m.get("22") if isinstance(m, dict) else next((x["publicPort"] for x in m if str(x.get("privatePort")) == "22"), None)
        if port and info.get("publicIp"):
            return info["publicIp"], str(port)
        if time.time() > deadline:
            sys.exit(f"SSH not ready (status {info.get('desiredStatus')}).")
        time.sleep(20)


def ssh(cmd, capture=False):
    host, port = ssh_target()
    r = subprocess.run(["ssh", *SSH_OPTS, "-p", port, f"root@{host}", cmd], capture_output=capture, text=True)
    return r.stdout if capture else r.returncode


def up(cloud="SECURE"):
    key = Path("~/.ssh/id_ed25519.pub").expanduser().read_text().strip()
    pod = call("POST", "/pods", {"name": "thick-80-20-train", "imageName": IMAGE, "gpuTypeIds": [GPU], "gpuCount": 1,
                                 "containerDiskInGb": 200, "volumeInGb": 0, "ports": ["22/tcp"], "cloudType": cloud,
                                 "env": {"PUBLIC_KEY": key}})
    STATE.write_text(json.dumps({"pod": pod["id"], "cost_per_hr": pod.get("costPerHr"), "started": time.time(),
                                 "key_var": os.environ.get("RUNPOD_KEY_VAR", "RUNPOD_API_KEY")}, indent=2))
    print("pod:", pod["id"], "| cost/hr:", pod.get("costPerHr"))


def launch():
    host, port = ssh_target(wait_s=900)
    for _ in range(30):  # sshd can lag the port mapping
        if ssh("mkdir -p /workspace/run/data /workspace/run/train") == 0:
            break
        time.sleep(20)
    for f in FILES:
        subprocess.run(["scp", *SSH_OPTS, "-P", port, str(ROOT / f), f"root@{host}:/workspace/run/{f}"], check=True)
    ssh("cd /workspace/run && nohup bash train/run_all.sh > run_all.log 2>&1 < /dev/null & echo launched")


def progress():
    s = state()
    hours = (time.time() - s["started"]) / 3600
    stage = ssh("cat /workspace/run/status 2>/dev/null || echo NONE", capture=True).strip()
    tail = ssh("tail -n 3 /workspace/run/run_all.log; tail -c 400 /workspace/run/train.log 2>/dev/null | tr '\\r' '\\n' | tail -n 2", capture=True)
    print(f"stage {stage} | {hours:.2f} h | ~${hours * (s['cost_per_hr'] or 0):.2f}\n{tail}")
    return stage


def pull():
    host, port = ssh_target()
    dest = ROOT / "output" / time.strftime("pull_%Y%m%d_%H%M%S")
    dest.mkdir(parents=True)
    e = f"ssh {' '.join(SSH_OPTS)} -p {port}"
    subprocess.run(["rsync", "-a", "-e", e, f"root@{host}:/workspace/run/output/", str(dest / "output")])
    subprocess.run(["rsync", "-a", "-e", e, "--include=*.log", "--include=*.txt", "--include=status", "--exclude=*",
                    f"root@{host}:/workspace/run/", str(dest)])
    print("pulled to", dest)
    return dest


def down():
    call("DELETE", f"/pods/{state()['pod']}")
    print("terminated", state()["pod"])


def finish(interval=180):
    while True:
        try:
            stage = progress()
        except Exception as e:  # noqa: BLE001 - a dropped connection should not end the watch
            print("progress check failed:", e); stage = "UNKNOWN"
        if stage == "DONE" or stage.endswith("FAILED"):
            pull(); down(); print("FINAL STAGE", stage); return
        time.sleep(interval)


if __name__ == "__main__":
    cmd, *args = sys.argv[1:]
    kw = {"cloud": args[args.index("--cloud") + 1]} if "--cloud" in args else {}
    {"up": up, "launch": launch, "progress": progress, "finish": finish, "pull": pull, "down": down}[cmd](**kw)
