# lean-prover-agent

Give it a theorem in Lean 4 and it tries to prove it. A language model writes the proof, Lean checks it, and if the proof fails, Lean's errors go back to the model for another try.

I run everything locally on an ASUS Ascent GX10 with [Goedel-Prover-V2 8B](https://huggingface.co/Goedel-LM/Goedel-Prover-V2-8B), and I'm testing it on miniF2F, a set of 488 competition-style problems. I haven't run the full benchmark yet.

## How it works

1. `model.py` asks the model for a proof.
2. `prover.py` attaches the proof to the original theorem and runs Lean. It rejects `sorry`, extra axioms and anything that times out.
3. `agent.py` sends the failed proof and the errors back, with the broken spot marked, until a proof passes or it runs out of tries.

There's also a `--blind` mode that starts from scratch on every try. Comparing the two shows whether the errors help or whether extra attempts do all the work.

## Quick start

You need an NVIDIA GPU with about 17 GB of free memory, [uv](https://docs.astral.sh/uv/) and [elan](https://github.com/leanprover/elan). The first run downloads the 16 GB model.

```bash
git clone https://github.com/zainbabar/lean-prover-agent.git
cd lean-prover-agent
(cd lean && lake exe cache get)   # prebuilt Mathlib
uv run get_minif2f.py             # download the problems
uv run agent.py mathd_algebra_10  # prove one
```

`uv run test_prover.py` runs the tests for the checker.

Lean and Mathlib are pinned to the June 2024 versions the model was built around. Newer ones rename lemmas, which breaks proofs that should pass.
