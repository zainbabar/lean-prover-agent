import argparse
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from pathlib import Path

from model import ask_model, connect, first_message, get_proof, wake_up
from prover import HEADER, check

ROOT = Path(__file__).parent

# the machine is shared, so only run a few copies of lean at a time
LEAN_SLOTS = threading.Semaphore(4)

# how many problems to work on at once. the h100 has much more memory for them
AT_ONCE = {"gx10": 16, "modal": 32}

# the most tokens the model can handle at once, with the problem, the history and its answer
WINDOW = 40960

# goedel's own wording for a retry
RETRY = """The proof (Round {}) is not correct. Following is the compilation error message, where we use <error></error> to signal the position of the error.

{}

Before producing the Lean 4 code to formally prove the given theorem, provide a detailed analysis of the error message."""


def solve(server, name, statement, tries, mode, live, out):
    first = first_message(HEADER + statement)
    history = []  # the failed tries that the model gets to see
    attempts = []

    for i in range(tries):
        if live:
            print(f"\n===== try {i + 1} of {tries}: the model is writing =====\n")
        messages = [first]
        for old in history:
            messages += old["messages"]
        answer, prompt_tokens, new_tokens, finished = ask_model(server, messages, live)
        if i == 0:
            first_tokens = prompt_tokens

        found = get_proof(name, answer)
        helpers, proof = found or ("", None)
        if found is None:
            error = "no complete Lean proof found in the answer"
            result = {"ok": False, "errors": [error], "feedback": error}
        else:
            with LEAN_SLOTS:
                result = check(name, statement, proof, helpers)
        if not finished and not result["ok"]:
            # all we have is a sketch, so what lean says about it doesn't mean much
            error = "ran out of room before finishing the proof"
            result = {"ok": False, "errors": [error], "feedback": error}
        attempts.append(
            {
                "server": server["name"],
                "answer": answer,
                "helpers": helpers,
                "proof": proof,
                "prompt_tokens": prompt_tokens,
                "new_tokens": new_tokens,
                "room": WINDOW - prompt_tokens,
                "finished": finished,
                **result,
            }
        )

        # save after every try, so a crash doesn't lose the earlier ones
        out.write_text(json.dumps(attempts, indent=2, ensure_ascii=False))

        passed = "PASSED" if result["ok"] else "FAILED"
        print(f"\n===== {name}, try {i + 1}: {passed} ({new_tokens} tokens) =====")
        if result["ok"]:
            break
        if live:
            print("\n\n".join(result["errors"]))

        # full: the model sees every failed answer and what lean said about it.
        # latest: only the last one. blind: nothing, so every try starts from scratch
        if mode == "blind":
            continue
        if not finished:
            # it needs more room, so clear everything and start over
            history = []
            continue
        if mode == "latest":
            history = []
        history.append(
            {
                "messages": [
                    {"role": "assistant", "content": answer},
                    {"role": "user", "content": RETRY.format(i, result["feedback"])},
                ],
                # lean's errors are about 3 letters per token
                "tokens": new_tokens + len(result["feedback"]) // 3,
            }
        )
        # keep a quarter of the window free for the next answer, like goedel does
        while (
            history
            and first_tokens + sum(x["tokens"] for x in history) > WINDOW * 3 / 4
        ):
            history.pop(0)

    return attempts


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "names", nargs="+", help="problems from the valid half of minif2f"
    )
    parser.add_argument("--tries", type=int, default=4)
    parser.add_argument(
        "--mode",
        choices=["full", "latest", "blind"],
        default="full",
        help="what a retry sees: every failed try, only the latest one, or nothing",
    )
    parser.add_argument(
        "--server",
        choices=["gx10", "modal"],
        default="gx10",
        help="where the model runs: here, or on a rented gpu that costs money",
    )
    args = parser.parse_args()

    # only the valid half, so we can't touch the test problems by accident
    lines = (ROOT / "data" / "minif2f.jsonl").read_text().splitlines()
    valid = {p["name"]: p for p in map(json.loads, lines) if p["split"] == "valid"}
    missing = [name for name in args.names if name not in valid]
    if missing:
        parser.error(f"not in the valid half of minif2f: {missing}")
    (ROOT / "runs").mkdir(exist_ok=True)

    server = connect(args.server)
    wake_up(server)

    def run(name):
        # with one problem we can watch it live, with more the text would get mixed up
        live = len(args.names) == 1
        if live:
            print(valid[name]["statement"])
        out = ROOT / "runs" / f"{name}_{args.mode}_{time.strftime('%m%d_%H%M%S')}.json"
        try:
            attempts = solve(
                server, name, valid[name]["statement"], args.tries, args.mode, live, out
            )
        except (OSError, HTTPException) as error:
            # one broken request shouldn't stop the other problems
            print(f"\n{name}: stopped early, {error}")
            return
        solved = "solved" if attempts[-1]["ok"] else "not solved"
        print(f"\n{name}: {solved} after {len(attempts)} tries, saved to {out}")

    with ThreadPoolExecutor(AT_ONCE[args.server]) as pool:
        list(pool.map(run, args.names))
