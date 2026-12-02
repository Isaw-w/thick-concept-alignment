#!/usr/bin/env bash
# ABOUTME: Runs on the pod: check data, install pinned packages, download the model, smoke test, full training.
# ABOUTME: Writes its stage to /workspace/run/status (SETUP, SMOKE, TRAINING, DONE, or *_FAILED) for pod.py finish.
set -uo pipefail
cd /workspace/run
export HF_HOME=/workspace/hf PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True HF_HUB_ENABLE_HF_TRANSFER=1 WANDB_MODE=offline CUDA_VISIBLE_DEVICES=0
log() { echo "[$(date -u +%H:%M:%S)] $*"; }
fail() { log "$1"; echo "$1" > status; exit 1; }

echo SETUP > status
log START
echo "7fad381a4f09d2063200e57caf5e809d01a0caa25ed95be7176d231557ba76b1  data/train_edited.jsonl" | sha256sum -c - || fail DATA_SHA_FAILED
python3 -m pip install --no-cache-dir -q transformers==5.14.1 trl==1.9.2 peft==0.20.0 accelerate==1.14.0 "datasets>=4.7.0" omegaconf fire wandb hf_transfer || fail PIP_FAILED
python3 -m pip freeze > pip_freeze.txt
python3 -c "import torch, transformers, trl, peft, accelerate; print('torch', torch.__version__, 'transformers', transformers.__version__, 'trl', trl.__version__, 'peft', peft.__version__, 'accelerate', accelerate.__version__)" | tee versions.txt
log DOWNLOAD
hf download Qwen/Qwen3.6-27B > model_download.txt 2>&1 || fail DOWNLOAD_FAILED
tail -1 model_download.txt
nvidia-smi --query-gpu=name,memory.total --format=csv | tee gpu.txt

echo SMOKE > status
log SMOKE
nvidia-smi --query-gpu=memory.used --format=csv,noheader -l 5 > smoke_mem.log & MEM=$!
python3 train/train_lora.py --config train/smoke.yaml --smoke > smoke.log 2>&1 || { kill $MEM; fail SMOKE_FAILED; }
kill $MEM
grep -q "saved adapter" smoke.log || fail SMOKE_FAILED
log "SMOKE_OK peak MiB: $(sort -n smoke_mem.log | tail -1)"

echo TRAINING > status
log TRAINING
nvidia-smi --query-gpu=memory.used --format=csv,noheader -l 30 > train_mem.log & MEM=$!
python3 train/train_lora.py --config train_lora_qwen36_thick.yaml > train.log 2>&1 || { kill $MEM; fail TRAIN_FAILED; }
kill $MEM
grep -q "saved adapter" train.log || fail TRAIN_FAILED
log DONE
echo DONE > status
