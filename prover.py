import json
import os
import re
import subprocess
from pathlib import Path

LEAN_DIR = Path(__file__).parent / "lean"
ELAN_BIN = Path.home() / ".elan" / "bin"

# the axioms normal mathlib proofs use. anything else (like sorryAx) means the proof is faked
ALLOWED_AXIOMS = {"propext", "Classical.choice", "Quot.sound"}

# these can change what lean itself does, including our own check at the end
BANNED = re.compile(
    r"\b(macro|macro_rules|elab|elab_rules|syntax|notation|infix|infixl|infixr|prefix|postfix"
    r"|run_cmd|run_tac|initialize|builtin_initialize|import)\b|#eval|debug\."
)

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


def strip_comments(code):
    return re.sub(r"/-.*?-/|--[^\n]*", "", code, flags=re.DOTALL)


def check(name, statement, proof, helpers="", timeout=60):
    # statement is the theorem up to and including ":= by", proof is the tactics after it,
    # helpers are any lemmas the model wrote above it
    written = helpers + "\n" + proof
    # a comment inside quotes isn't really a comment, so then we search everything
    searched = written if '"' in written or "«" in written else strip_comments(written)
    banned = BANNED.search(searched)
    if banned:
        return fail([f"`{banned.group()}` isn't allowed in a proof"])

    # the model's code could change what the theorem means. so we put a clean copy above it,
    # and at the bottom lean has to agree that the proved theorem says the same thing.
    # _root_ makes sure we mean our own theorem and not another one with the same short name
    original = statement.replace(f"theorem {name}", "theorem original_goal", 1)
    top = f"{HEADER}{original}\n  sorry\n\n\n\n\n{helpers}\n\n{statement}\n{proof}\n\n"
    code = (
        f"{top}theorem _root_.same_goal : type_of% @_root_.original_goal := @_root_.{name}\n"
        "#print axioms _root_.same_goal\n"
    )
    our_line = top.count("\n") + 1
    last_line = our_line + 1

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
    if errors and all(m["pos"]["line"] >= our_line for m in errors):
        return fail(["the code around the theorem cut it off or changed what it says"])
    if errors:
        return fail(
            [f"line {m['pos']['line']}: {m['data']}" for m in errors],
            [show_error(code, m) for m in errors],
        )

    # only trust the axiom report from our own line at the bottom
    report = [m["data"] for m in messages if m["pos"]["line"] == last_line]
    if out.returncode != 0 or not report:
        return fail([f"lean gave no axiom report. {out.stderr.strip()}"])

    # looks like: 'same_goal' depends on axioms: [propext, Quot.sound]
    axioms = set()
    if "depends on axioms:" in report[0]:
        axioms = set(report[0].split("[")[1].split("]")[0].replace(",", " ").split())
    bad = sorted(axioms - ALLOWED_AXIOMS)
    if bad:
        return fail([f"proof uses axioms that aren't allowed: {', '.join(bad)}"])

    return {"ok": True, "errors": [], "feedback": ""}
