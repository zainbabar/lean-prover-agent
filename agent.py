import argparse
import json
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from pathlib import Path

from model import (
    MODEL,
    SAMPLING,
    ask_model,
    connect,
    count_tokens,
    first_message,
    get_proof,
    wake_up,
)
from prover import HEADER, CheckerError, check, fail

ROOT = Path(__file__).parent

# the machine is shared, so only run a few copies of lean at a time
LEAN_SLOTS = threading.Semaphore(4)

# how many answers the model writes at once. the h100 has much more memory for them
AT_ONCE = {"gx10": 16, "modal": 32}
MODEL_SLOTS = {name: threading.Semaphore(n) for name, n in AT_ONCE.items()}

# the most tokens the model can handle at once, with the problem, the history and its answer
WINDOW = 40960

# these are false the way they're written in lean, so no proof can pass and we skip them.
# each one has a counterexample that lean checked
FALSE = {
    "aime_1984_p5": "a = -64, b = 8 fits, because log ignores the minus sign",
    "aime_1988_p3": "x = 1 fits, because every log in it is 0",
    "amc12a_2002_p21": "the third term can be anything, so 3 terms can pass 10000",
    "amc12a_2020_p13": "1 / c is 0 for whole numbers, so b can be anything",
    "imo_1962_p4": "x = 0 is listed as a solution, but it isn't one",
    "mathd_numbertheory_126": "a = 1480 also fits",
    "imo_1982_p1": "minus stops at 0 for whole numbers, so f 1982 can be 661",
}

# goedel's own wording for a retry
RETRY = """The proof (Round {}) is not correct. Following is the compilation error message, where we use <error></error> to signal the position of the error.

{}

Before producing the Lean 4 code to formally prove the given theorem, provide a detailed analysis of the error message."""


def save(path, data):
    # write next to it and then swap, so a crash halfway can't ruin the old file
    new = Path(f"{path}.new")
    new.write_text(json.dumps(data, indent=2, ensure_ascii=False))
    new.replace(path)


def same_as(tries, attempt):
    # the first earlier try with this exact proof, or None if it's new.
    # comments and spaces don't count. we only write it down, the model never hears about it
    def strip(a):
        code = re.sub(r"/-.*?-/", "", a["helpers"] + a["proof"], flags=re.DOTALL)
        return "".join(re.sub(r"--.*", "", code).split())

    if attempt["proof"] is None:
        return None
    for number, old in enumerate(tries, start=1):
        if old["proof"] is not None and strip(old) == strip(attempt):
            return number
    return None


def build_messages(server, first, tries, mode):
    # what the model gets to see, and which of its earlier tries are in there.
    # full: every failed answer and what lean said about it. latest: only the last one.
    # blind: nothing, so every try starts from scratch
    # restart: like full, but once it repeats an earlier proof it forgets everything
    seen = []
    start = 0  # how many tries came before the last restart
    for number, attempt in enumerate(tries, start=1):
        if attempt["reason"] == "no room":
            # it needs more room, so forget everything and start over
            seen = []
        elif mode == "restart" and attempt["repeat_of"] is not None:
            # it's stuck, so start a new conversation
            seen = []
            start = number
        else:
            seen.append(number)
    if mode == "blind":
        seen = []
    if mode == "latest":
        seen = seen[-1:]

    while True:
        messages = [first]
        for number in seen:
            attempt = tries[number - 1]
            feedback = RETRY.format(number - 1 - start, attempt["feedback"])
            messages.append({"role": "assistant", "content": attempt["answer"]})
            messages.append({"role": "user", "content": feedback})
        # keep a quarter of the window free for the answer, like goedel does
        if not seen or count_tokens(server, messages) <= WINDOW * 3 / 4:
            return messages, seen
        seen = seen[1:]


def one_try(server, name, statement, messages, live):
    with MODEL_SLOTS[server["name"]]:
        answer, prompt_tokens, new_tokens, finished = ask_model(server, messages, live)
    found = get_proof(name, answer)
    helpers, proof = found or ("", None)
    if found is None:
        result = fail("no proof", ["no complete Lean proof found in the answer"])
    else:
        with LEAN_SLOTS:
            result = check(name, statement, proof, helpers)
    if not finished and not result["ok"]:
        # all we have is a sketch, so what lean says about it doesn't mean much
        result = fail("no room", ["ran out of room before finishing the proof"])
    return {
        "answer": answer,
        "helpers": helpers,
        "proof": proof,
        "prompt_tokens": prompt_tokens,
        "new_tokens": new_tokens,
        "room": WINDOW - prompt_tokens,
        "finished": finished,
        **result,
    }


def solve(server, name, statement, tries, attempts, live, folder):
    # attempts is {mode: []}, and every try gets added to it. that way the caller still has them
    # if something breaks halfway
    first = first_message(HEADER + statement)

    for i in range(tries):
        # when two modes are about to send the exact same thing, ask once and give both the same
        # answer. full and latest only differ from try 3 on, so a lucky start helps them equally
        groups = {}
        for mode in attempts:
            if attempts[mode] and attempts[mode][-1]["ok"]:
                continue
            messages, seen = build_messages(server, first, attempts[mode], mode)
            group = groups.setdefault(json.dumps(messages), (messages, seen, []))
            group[2].append(mode)
        if not groups:
            break
        if live:
            print(f"\n===== try {i + 1} of {tries}: the model is writing =====\n")

        def work(group):
            messages, seen, sharing = group
            attempt = one_try(server, name, statement, messages, live)
            attempt = {"modes": sharing, "saw": seen, **attempt}
            # save after every try, so a crash doesn't lose the earlier ones
            for mode in sharing:
                # two modes can share this try but have different earlier ones
                repeat = same_as(attempts[mode], attempt)
                attempts[mode].append({**attempt, "repeat_of": repeat})
                save(f"{folder}/{name}_{mode}.json", attempts[mode])
            number = len(attempts[sharing[0]])
            print(
                f"\n===== {name}, {' + '.join(sharing)}, try {number}: "
                f"{attempt['reason']} ({attempt['new_tokens']} tokens) ====="
            )
            if live and not attempt["ok"]:
                print("\n\n".join(attempt["errors"]))

        with ThreadPoolExecutor(len(groups)) as pool:
            list(pool.map(work, groups.values()))


def run_all(server, problems, tries, modes, folder):
    # problems is {name: statement}. returns True if nothing broke along the way
    results = {}
    retries = {mode: [] for mode in modes}
    lock = threading.Lock()

    def run(name):
        # with one problem we can watch it live, with more the text would get mixed up
        live = len(problems) == 1 and len(modes) == 1
        attempts = {mode: [] for mode in modes}
        problem = None
        try:
            solve(server, name, problems[name], tries, attempts, live, folder)
        except (OSError, HTTPException, ValueError, CheckerError) as error:
            problem = error
        result = {}
        for mode, done in attempts.items():
            if done and done[-1]["ok"]:
                result[mode] = f"solved on try {len(done)}"
            elif len(done) == tries:
                result[mode] = "not solved"
            else:
                # something on our side broke. that isn't a wrong proof, so don't count it as one
                result[mode] = f"stopped: {problem}"
        # one at a time, they all write the same file
        with lock:
            results[name] = result
            for mode, done in attempts.items():
                retries[mode] += done[1:]
            save(f"{folder}/results.json", results)

    with ThreadPoolExecutor(AT_ONCE[server["name"]]) as pool:
        list(pool.map(run, problems))

    print(f"\n===== done, everything is in {folder} =====")
    for name in problems:
        for mode, result in results[name].items():
            print(f"{name}, {mode}: {result}")
    print()
    for mode, done in retries.items():
        repeats = sum(attempt["repeat_of"] is not None for attempt in done)
        print(f"{mode}: {repeats} of {len(done)} retries repeated an earlier proof")
    stopped = [name for name in problems if "stopped" in str(results[name])]
    if stopped:
        print(f"\n{len(stopped)} problems stopped early, so this run isn't complete")
    return not stopped


def pick(names, everything, valid):
    # which problems to run, as {name: statement}. valid is {name: statement} too
    if everything == bool(names):
        raise ValueError("give some problem names, or --all")
    if everything:
        return {name: valid[name] for name in valid if name not in FALSE}
    for name in names:
        if name in FALSE:
            raise ValueError(f"{name} is false as written: {FALSE[name]}")
    missing = [name for name in names if name not in valid]
    if missing:
        raise ValueError(f"not in the valid half of minif2f: {missing}")
    return {name: valid[name] for name in names}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "names", nargs="*", help="problems from the valid half of minif2f"
    )
    parser.add_argument(
        "--all", action="store_true", help="every valid problem that isn't known false"
    )
    parser.add_argument("--tries", type=int, default=4)
    parser.add_argument(
        "--mode",
        nargs="+",
        choices=["full", "latest", "blind", "restart"],
        default=["full"],
        help="what a retry sees: every failed try, only the latest one, nothing, or "
        "every failed try until it repeats itself and starts over. "
        "give more than one to compare them",
    )
    parser.add_argument(
        "--server",
        choices=["gx10", "modal"],
        default="gx10",
        help="where the model runs: here, or on a rented gpu that costs money",
    )
    args = parser.parse_args()
    if args.tries < 1:
        parser.error("--tries has to be at least 1")
    modes = list(dict.fromkeys(args.mode))

    # only the valid half, so we can't touch the test problems by accident
    lines = (ROOT / "data" / "minif2f.jsonl").read_text().splitlines()
    problems = [p for p in map(json.loads, lines) if p["split"] == "valid"]
    valid = {p["name"]: p["statement"] for p in problems}
    try:
        problems = pick(args.names, args.all, valid)
    except ValueError as error:
        parser.error(str(error))
    if len(problems) == 1:
        print(*problems.values())

    server = connect(args.server)
    wake_up(server)

    folder = ROOT / "runs" / time.strftime("%m%d_%H%M%S")
    folder.mkdir(parents=True)
    commit = ["git", "describe", "--always", "--dirty"]
    settings = {
        "problems": list(problems),
        "modes": modes,
        "tries": args.tries,
        "server": args.server,
        "model": MODEL,
        "sampling": SAMPLING,
        "code": subprocess.run(
            commit, cwd=ROOT, capture_output=True, text=True, check=False
        ).stdout.strip(),
    }
    save(folder / "settings.json", settings)
    if not run_all(server, problems, args.tries, modes, folder):
        sys.exit(1)
