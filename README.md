# lean-prover-agent

An LLM agent that takes a proof written in plain English and turns it into Lean 4. The output is either Lean that checks or the exact step where the proof breaks.

This is the project where I don't handicap myself. I use AI and every skill I have on something that pushes me, and it combines two things I love: proofs and math on one side, AI and coding on the other.

The prover isn't built yet, and what this project becomes isn't decided. The stages below are my current plan: Stage 1 is the prover, Stage 2 is the main goal, and there's an optional add-on after that. I'm not locked into any of it, stages included, and it's all open to discussion.

## Stage 1: the engine

An LLM prover with a retry loop. It writes a proof in Lean 4 (with Mathlib), checks it with the Lean compiler, reads the errors, and tries again.

I run a 7-8B prover model (DeepSeek-Prover-V2 7B or Goedel-Prover-V2 8B) locally on an ASUS Ascent GX10 and benchmark on miniF2F, where the statements are already formal.

Questions:

- Does feeding Lean's error messages back to the model beat blind retries (resampling with no feedback) at the same attempt budget?
- What kinds of failures show up, and which ones does error feedback actually fix?

What I'm building:

- Agent loop: generate a proof, check it with Lean, parse the errors, retry with the feedback in context.
- Baseline: blind retries with the same budget.
- Benchmark: miniF2F, pass rate vs. number of attempts for each strategy.
- Failure analysis: categorize the errors Lean returns (syntax, unknown identifiers, tactic failures, type mismatches, timeouts, etc.) and see where each strategy breaks.

This stage stands on its own as a complete project, even without Stage 2.

## Stage 2: English into Lean

This is the main goal, and it's called autoformalization. The input is real MATH 135 and MATH 235 proofs (Waterloo's intro proofs and linear algebra courses) written in plain English. The output is Lean that checks, or the exact step where the proof breaks.

The open problem is faithfulness. The model can write Lean that compiles but proves a slightly different statement than the English one, and the compiler can't catch that because it never sees the English.

### The result that matters

I take proofs, plant mistakes in them, and measure how many the system catches compared with just asking a frontier model like Claude.

I also run correct proofs through both and report false alarms next to the catch rate. Lean rejecting a proof doesn't always mean the proof is wrong, since the prover may have failed to formalize a correct step. Without the false alarms, a system that rejects everything would score 100%.

That comparison answers "why not just use Claude?" A chat model can read a proof and say it looks right, but it can be wrong. When Lean accepts a proof, that proof is correct for the formal statement it was given. A chat model can't give that guarantee. It only carries over to the English proof if the translation is faithful, which is why faithfulness is the hard part.

## Optional add-on: fine-tuning

Fine-tune the small prover on its own successful proofs and see if it can beat a frontier model on miniF2F-style problems.

## Ideas / possible directions

I haven't committed to any of these:

- **Lemma search:** premise retrieval over Mathlib, so the prover can look up lemmas it needs.
- **Faithfulness benchmark:** English statements paired with Lean versions, each labelled faithful or subtly wrong.
- **Self-improvement loop:** proofs Lean accepts become training data, and the retrained prover goes back to proving. This is the fine-tuning add-on run repeatedly.
- **Counterexample finder:** when a statement is false, find a counterexample that shows it.
- **Proof repair:** fix proofs that break when Mathlib updates.
- **MATH 235 library:** the course's key theorems in English and Lean, side by side.

## Setup

TBD.
