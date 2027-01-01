#!/bin/bash
# loads the model once and keeps it running, so the other scripts don't have to
# stop it with ctrl+c
cd "$(dirname "$0")"

# only this machine can reach it
# the gx10 is shared, so memory is capped: 16 GB for the model, 16 GB for the proofs being written
# vllm's default attention code crashes on the gx10 (the driver won't take it), triton's works
# context has to fit an old answer (8192), lean's errors and a new answer (8192)
uv run vllm serve Goedel-LM/Goedel-Prover-V2-8B \
    --host 127.0.0.1 \
    --port 8017 \
    --dtype bfloat16 \
    --max-model-len 20480 \
    --max-num-seqs 16 \
    --kv-cache-memory-bytes 16G \
    --gpu-memory-utilization 0.35 \
    --attention-backend TRITON_ATTN \
    --generation-config vllm
