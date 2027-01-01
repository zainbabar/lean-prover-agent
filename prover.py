import json
import os
import subprocess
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
        + f"\n```\n\nError Message: {message['data']}"
    )


def fail(errors, feedback=None):
    # errors are short and for us to read, feedback is the longer version the model gets
    feedback = feedback or errors
    numbered = [f"Error {i}:\n\n{text}" for i, text in enumerate(feedback[:8], start=1)]
    return {"ok": False, "errors": errors, "feedback": "\n\n".join(numbered)}


def check(name, statement, proof, timeout=60):
    # statement is everything up to and including ":= by", proof is the tactics after it.
    # we join them ourselves so the model can't change the theorem
    code = f"{statement}\n{proof}\n\n#print axioms {name}\n"
    last_line = code.count("\n")

    try:
        out = subprocess.run(
            ["lean", "--stdin", "--json"],
            input=code,
            cwd=LEAN_DIR,
            env=ENV,
            capture_output=True,
            text=True,
            check=False,  # lean exits with 1 on a bad proof, we handle that below
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return fail([f"timed out after {timeout}s"])

    # lean prints one json message per line
    messages = [
        json.loads(line) for line in out.stdout.splitlines() if line.startswith("{")
    ]
    errors = [m for m in messages if m["severity"] == "error"]
    if errors:
        return fail(
            [f"line {m['pos']['line']}: {m['data']}" for m in errors],
            [show_error(code, m) for m in errors],
        )

    # only trust the axiom report from our own line at the bottom
    report = [m["data"] for m in messages if m["pos"]["line"] == last_line]
    if out.returncode != 0 or not report:
        return fail([f"lean gave no axiom report. {out.stderr.strip()}"])

    # looks like: 'foo' depends on axioms: [propext, Quot.sound]
    axioms = set()
    if "depends on axioms:" in report[0]:
        axioms = set(report[0].split("[")[1].split("]")[0].replace(",", " ").split())
    bad = sorted(axioms - ALLOWED_AXIOMS)
    if bad:
        return fail([f"proof uses axioms that aren't allowed: {', '.join(bad)}"])

    return {"ok": True, "errors": [], "feedback": ""}
