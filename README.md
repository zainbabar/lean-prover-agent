# lean-prover-agent

An LLM agent that writes formal proofs in Lean 4 (with Mathlib), checks them with the Lean compiler, and feeds Lean's errors back to the model so it can fix its proof and try again.

I run a 7-8B prover model (DeepSeek-Prover-V2 7B or Goedel-Prover-V2 8B) locally on an ASUS Ascent GX10 and benchmark on miniF2F.

## Questions

- Does feeding Lean's error messages back to the model beat blind retries (resampling with no feedback) at the same attempt budget?
- What kinds of failures show up, and which ones does error feedback actually fix?

## Plan

- Agent loop: generate a proof, check it with Lean, parse the errors, retry with the feedback in context.
- Baseline: blind retries with the same budget.
- Benchmark: miniF2F, pass rate vs. number of attempts for each strategy.
- Failure analysis: categorize the errors Lean returns (syntax, unknown identifiers, tactic failures, type mismatches, timeouts, etc.) and see where each strategy breaks.

## Setup

TBD.
