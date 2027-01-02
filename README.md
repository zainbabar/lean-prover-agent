# lean-prover-agent

Give it a theorem in Lean 4 and it tries to prove it. A language model writes the proof, Lean checks it, and if the proof fails, Lean's errors go back to the model for another try.

The question I want to answer: do Lean's errors really help the model, or do the extra tries do all the work?

The model is [Goedel-Prover-V2 8B](https://huggingface.co/Goedel-LM/Goedel-Prover-V2-8B), running on an ASUS Ascent GX10 or a rented H100. I'm testing it on miniF2F, a set of 488 competition-style problems. I've done a small trial run, and the full benchmark is next.

## How it works

1. `server/start.sh` loads the model once with vLLM and keeps it running. It can write 16 proofs at the same time.
2. `model.py` asks the model for a proof.
3. `prover.py` attaches the proof to the original theorem and compiles it in a sandbox. A second copy of Lean then compares the theorem with the original and checks the proof again. It only passes if the theorem is still the same, nothing was skipped, and it uses no extra axioms.
4. `agent.py` sends the failed proofs and their errors back, with the broken spots marked, until a proof passes or it runs out of tries.

A retry can see five different things, and comparing them is the experiment:

| `--mode` | What the model sees on a retry |
|---|---|
| `full` (default) | every failed proof and its errors, dropping the oldest when they take up too much room |
| `latest` | only the last failed proof and its errors |
| `blind` | nothing, it starts from scratch |
| `restart` | the same as `full`, until it repeats an earlier proof. Then it forgets everything and starts over |
| `patch` | only the step that broke, as its own small theorem. After 4 failed tries at it, it starts over |

`--mode full latest` runs both, and they share every try where the model would see the same thing.

## Quick start

You need an NVIDIA GPU with about 35 GB of free memory, [uv](https://docs.astral.sh/uv/), [elan](https://github.com/leanprover/elan) and bubblewrap (`apt install bubblewrap`), so Linux only. The server's lock file is for ARM Linux like the GX10, and its first start downloads the 16 GB model.

```bash
git clone https://github.com/zainbabar/lean-prover-agent.git
cd lean-prover-agent
(cd lean && lake exe cache get)   # prebuilt Mathlib
uv run get_minif2f.py             # download the problems
server/start.sh                   # leave this running
```

Then in a second terminal:

```bash
uv run agent.py mathd_algebra_10                     # watch it prove one
uv run agent.py mathd_algebra_116 mathd_algebra_13   # or a few at once
```

<details>
<summary>Running the model on a rented GPU instead</summary>

The model can also run on an H100 from [Modal](https://modal.com), which is much faster but costs money. It turns on when a request comes in and off after about a minute without one. Lean still runs locally.

```bash
uv run modal setup
uv run modal deploy server/modal_server.py
mkdir -p ~/.config/lean-prover
(umask 077; uv run modal workspace proxy-tokens create --name lean-prover --json > ~/.config/lean-prover/modal_token.json)
uv run modal workspace proxy-tokens allow YOUR_TOKEN_ID main   # the Modal-Key in that file
uv run agent.py mathd_algebra_10 --server modal
```

</details>

## Tests

`uv run test_prover.py` tests the checker and `uv run test_agent.py` and `uv run test_patch.py` test the retry loop.

Lean and Mathlib are pinned to the June 2024 versions the model was built around. Newer ones rename lemmas, which breaks proofs that should pass.
