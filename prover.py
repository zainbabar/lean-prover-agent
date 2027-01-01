import json
import os
import subprocess
import tempfile
from pathlib import Path

LEAN_DIR = Path(__file__).parent / "lean"
ELAN_BIN = Path.home() / ".elan" / "bin"

# the axioms normal mathlib proofs use. anything else (like sorryAx) means the proof is faked
ALLOWED_AXIOMS = {"propext", "Classical.choice", "Quot.sound"}

# goes above every theorem. same as goedel's, except they let lean try forever (0)
HEADER = """import Mathlib
import Aesop

set_option maxHeartbeats 400000

open BigOperators Real Nat Topology Rat

"""


def lean_env():
    # ask lake where mathlib lives, so we can call lean directly
    env = os.environ.copy()
    env["PATH"] = f"{ELAN_BIN}:{env['PATH']}"
    out = subprocess.run(
        ["lake", "env", "printenv", "LEAN_PATH"],
        cwd=LEAN_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    env["LEAN_PATH"] = out.stdout.strip()
    return env


ENV = lean_env()


def shorten(text):
    # lean prints everything it knows, which can be thousands of tokens. the error is at the
    # start and the goal is at the end, so keep those
    if len(text) <= 2000:
        return text
    return text[:1000] + "\n... --[Truncated]-- ...\n" + text[-1000:]


def show_error(code, message):
    # show the code around the error, with <error> tags on the exact spot, like goedel was trained on
    lines = code.split("\n")
    start, end = message["pos"], message["endPos"] or message["pos"]
    first, last = start["line"] - 1, end["line"] - 1

    # add the closing tag first so it doesn't shift the opening one
    lines[last] = (
        lines[last][: end["column"]] + "</error>" + lines[last][end["column"] :]
    )
    lines[first] = (
        lines[first][: start["column"]] + "<error>" + lines[first][start["column"] :]
    )

    marked = lines[first : last + 1]
    if len(marked) > 7:
        marked = marked[:6] + ["... --[Truncated]-- ..."] + marked[-1:]
    snippet = lines[max(0, first - 4) : first] + marked + lines[last + 1 : last + 2]
    return (
        "Corresponding Code:\n```lean4\n"
        + "\n".join(snippet)
        + f"\n```\n\nError Message: {shorten(message['data'])}"
    )


def fail(errors, feedback=None):
    # errors are short and for us to read, feedback is the longer version the model gets
    feedback = feedback or errors
    numbered = [f"Error {i}:\n\n{text}" for i, text in enumerate(feedback[:8], start=1)]
    return {"ok": False, "errors": errors, "feedback": "\n\n".join(numbered)}


def run_lean(args, code="", timeout=60):
    # 8 GB of memory at most, the machine is shared
    return subprocess.run(
        ["lean", "--memory=8192", *args],
        input=code,
        cwd=LEAN_DIR,
        env=ENV,
        capture_output=True,
        text=True,
        check=False,  # lean exits with 1 on a bad proof, we handle that ourselves
        timeout=timeout,
    )


def check(name, statement, proof, helpers="", timeout=60):
    # statement is the theorem up to and including ":= by", proof is the tactics after it,
    # helpers are any lemmas the model wrote above it
    code = f"{HEADER}{helpers}\n\n{statement}\n{proof}\n"
    with tempfile.TemporaryDirectory() as folder:
        goal_file, proof_file = f"{folder}/goal.olean", f"{folder}/proof.olean"
        try:
            # 1. does the proof compile?
            out = run_lean(["--stdin", "--json", "-o", proof_file], code, timeout)
            # lean prints one json message per line
            lines = [x for x in out.stdout.splitlines() if x.startswith("{")]
            errors = [m for m in map(json.loads, lines) if m["severity"] == "error"]
            if errors:
                return fail(
                    [f"line {m['pos']['line']}: {m['data']}" for m in errors],
                    [show_error(code, m) for m in errors],
                )
            if out.returncode != 0:
                return fail([f"lean crashed. {shorten(out.stderr.strip())}"])

            # 2. the model's code could have changed what the theorem means, or even how lean
            # behaves. so we compile a clean copy of the theorem without any of it, and a separate
            # lean compares the two and checks the proof again. see lean/Judge.lean
            clean = f"{HEADER}{statement}\n  sorry\n"
            run_lean(["--stdin", "-o", goal_file], clean, timeout)
            judge = run_lean(
                ["--run", "Judge.lean", goal_file, proof_file, name], "", timeout
            )
        except subprocess.TimeoutExpired:
            return fail([f"timed out after {timeout}s"])

    verdict = judge.stdout.split()
    if verdict in (["missing"], ["changed"]):
        return fail(["the code around the theorem cut it off or changed what it says"])
    if judge.returncode != 0 or verdict[:1] != ["axioms"]:
        return fail([f"the final check failed. {shorten(judge.stderr.strip())}"])
    bad = sorted(set(verdict[1:]) - ALLOWED_AXIOMS)
    if bad:
        return fail([f"proof uses axioms that aren't allowed: {', '.join(bad)}"])

    return {"ok": True, "errors": [], "feedback": ""}
