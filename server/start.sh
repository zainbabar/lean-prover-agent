#!/bin/bash
# loads the model once and keeps it running, so the other scripts don't have to
# stop it with ctrl+c
cd "$(dirname "$0")"

# only this machine can reach it
# the gx10 is shared, so memory is capped: 16 GB for the model, 16 GB for the proofs being written
# vllm's default attention code crashes on the gx10 (the driver won't take it), triton's works
# 40960 is the most the model can read, enough for 3 failed answers, lean's errors and a new answer
uv run vllm serve Goedel-LM/Goedel-Prover-V2-8B \
    --revision dfd02e6271a58375dfbf3ece0175277cf6b6a89a \
    --host 127.0.0.1 \
    --port 8017 \
    --dtype bfloat16 \
    --max-model-len 40960 \
    --max-num-seqs 16 \
    --kv-cache-memory-bytes 16G \
    --gpu-memory-utilization 0.35 \
    --attention-backend TRITON_ATTN \
    --generation-config vllm
