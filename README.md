# lean-prover-agent

Give it a theorem in Lean 4 and it tries to prove it. A language model writes the proof, Lean checks it, and if the proof fails, Lean's errors go back to the model for another try.

I run everything locally on an ASUS Ascent GX10 with [Goedel-Prover-V2 8B](https://huggingface.co/Goedel-LM/Goedel-Prover-V2-8B), and I'm testing it on miniF2F, a set of 488 competition-style problems. I haven't run the full benchmark yet.

## How it works

1. `server/start.sh` loads the model once with vLLM and keeps it running. It can write 16 proofs at the same time.
2. `model.py` asks the model for a proof.
3. `prover.py` attaches the proof to the original theorem and compiles it in a sandbox. A second copy of Lean then compares the theorem with the original and checks the proof again. It only passes if the theorem is still the same, nothing was skipped, and it uses no extra axioms.
4. `agent.py` sends the failed proofs and their errors back, with the broken spots marked, until a proof passes or it runs out of tries.

By default a retry sees every earlier failure, and the oldest ones are dropped when they take up too much room. `--mode latest` shows it only the last one, and `--mode blind` starts from scratch. Comparing them shows whether the errors help or whether extra attempts do all the work. `--mode full latest` runs both, and they share every try where the model would see the same thing.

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

### Faster, on a rented GPU

The GX10 is slow for quick experiments, so the model can also run on an H100 from [Modal](https://modal.com). It turns on when a request comes in and off after a minute without one. Lean still runs locally.

```bash
uv run modal setup
uv run modal deploy server/modal_server.py
mkdir -p ~/.config/lean-prover
(umask 077; uv run modal workspace proxy-tokens create --name lean-prover --json > ~/.config/lean-prover/modal_token.json)
uv run modal workspace proxy-tokens allow YOUR_TOKEN_ID main   # the Modal-Key in that file
uv run agent.py mathd_algebra_10 --server modal
```

`uv run test_prover.py` tests the checker and `uv run test_agent.py` tests the retry loop.

Lean and Mathlib are pinned to the June 2024 versions the model was built around. Newer ones rename lemmas, which breaks proofs that should pass.
