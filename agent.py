import argparse
import json
import time
from pathlib import Path

from model import ask_model, first_message, get_proof, load_model
from prover import HEADER, check

ROOT = Path(__file__).parent

# goedel's own wording for a retry
RETRY = """The proof (Round {}) is not correct. Following is the compilation error message, where we use <error></error> to signal the position of the error.

{}

Before producing the Lean 4 code to formally prove the given theorem, provide a detailed analysis of the error message."""


def solve(tokenizer, model, name, statement, tries, blind):
    messages = [first_message(statement)]
    attempts = []

    for i in range(tries):
        print(f"\n===== try {i + 1} of {tries}: the model is writing =====\n")
        answer, prompt_tokens, new_tokens = ask_model(tokenizer, model, messages)

        proof = get_proof(name, answer)
        if proof is None:
            error = "no complete Lean proof found in the answer"
            result = {"ok": False, "errors": [error], "feedback": error}
        else:
            result = check(name, statement, proof)
        attempts.append(
            {
                "answer": answer,
                "proof": proof,
                "prompt_tokens": prompt_tokens,
                "new_tokens": new_tokens,
                **result,
            }
        )

        print(f"\n===== try {i + 1}: {'PASSED' if result['ok'] else 'FAILED'} =====\n")
        if result["ok"]:
            break
        print("\n\n".join(result["errors"]))

        # feedback mode: show the model its last answer and what lean said about it.
        # blind mode: leave messages alone, so the next try starts from scratch
        if not blind:
            messages = [
                first_message(statement),
                {"role": "assistant", "content": answer},
                {"role": "user", "content": RETRY.format(i, result["feedback"])},
            ]

    return attempts


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("name", help="a problem from the valid half of minif2f")
    parser.add_argument("--tries", type=int, default=4)
    parser.add_argument(
        "--blind", action="store_true", help="retry from scratch, without lean's errors"
    )
    args = parser.parse_args()

    # only the valid half, so we can't touch the test problems by accident
    lines = (ROOT / "data" / "minif2f.jsonl").read_text().splitlines()
    valid = {p["name"]: p for p in map(json.loads, lines) if p["split"] == "valid"}
    statement = HEADER + valid[args.name]["statement"]
    print(valid[args.name]["statement"])

    tokenizer, model = load_model()
    attempts = solve(tokenizer, model, args.name, statement, args.tries, args.blind)

    mode = "blind" if args.blind else "feedback"
    out = ROOT / "runs" / f"{args.name}_{mode}_{time.strftime('%m%d_%H%M%S')}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(attempts, indent=2, ensure_ascii=False))
    print(
        f"\n{'solved' if attempts[-1]['ok'] else 'not solved'} after {len(attempts)} tries, saved to {out}"
    )
