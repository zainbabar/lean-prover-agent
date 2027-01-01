import json
import os
import shutil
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


def ask_lake(*args):
    # ask lake where lean and mathlib live, so we can call lean directly
    env = {**os.environ, "PATH": f"{ELAN_BIN}:{os.environ['PATH']}"}
    command = ["lake", "env", *args]
    out = subprocess.run(
        command, cwd=LEAN_DIR, env=env, capture_output=True, text=True, check=True
    )
    return out.stdout.strip()


LEAN_PATH = ask_lake("printenv", "LEAN_PATH")
TOOLCHAIN = ask_lake("lean", "--print-prefix")

# a proof can run code while it compiles, so lean runs in a box (bubblewrap). it has no internet,
# and sees none of our files except lean and mathlib, which it can't change
BOX = f"""bwrap --unshare-all --die-with-parent --clearenv
    --ro-bind /usr /usr --ro-bind /lib /lib --ro-bind-try /lib64 /lib64
    --proc /proc --dev /dev --tmpfs /tmp
    --ro-bind {TOOLCHAIN} {TOOLCHAIN} --ro-bind {LEAN_DIR} {LEAN_DIR}
    --setenv PATH {TOOLCHAIN}/bin:/usr/bin --setenv LEAN_PATH {LEAN_PATH} --chdir {LEAN_DIR}""".split()


class CheckerError(Exception):
    # something on our side broke, so we can't say if the proof is right or wrong
    pass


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


def fail(reason, errors, feedback=None):
    # errors are short and for us to read, feedback is the longer version the model gets
    feedback = feedback or errors
    numbered = [f"Error {i}:\n\n{text}" for i, text in enumerate(feedback[:8], start=1)]
    return {
        "ok": False,
        "reason": reason,
        "errors": errors,
        "feedback": "\n\n".join(numbered),
    }


def run_lean(args, code="", timeout=60, folder=None, mount="--ro-bind"):
    # folder is the only thing of ours lean can see, and with --bind it can also write there.
    # 8 GB of memory at most, the machine is shared
    extra = [mount, folder, folder] if folder else []
    return subprocess.run(
        [*BOX, *extra, f"{TOOLCHAIN}/bin/lean", "--memory=8192", *args],
        input=code,
        capture_output=True,
        text=True,
        check=False,  # lean exits with 1 on a bad proof, we handle that ourselves
        timeout=timeout,
    )


def compile_clean(statement, folder):
    # the theorem alone, without anything the model wrote. this always works, unless we broke something
    goal_file = f"{folder}/goal.olean"
    clean = f"{HEADER}{statement}\n  sorry\n"
    try:
        goal = run_lean(["--stdin", "-o", goal_file], clean, 60, folder, "--bind")
    except subprocess.TimeoutExpired:
        raise CheckerError("the theorem itself took too long to load") from None
    if goal.returncode != 0:
        raise CheckerError(f"the theorem itself doesn't load. {goal.stdout}")
    return goal_file


def judge(name, statement, proof_file, timeout):
    # the model's code could have changed what the theorem means, or even how lean behaves. so we
    # compile a clean copy of the theorem without any of it, and a separate lean compares the two
    # and checks the proof again. see lean/Judge.lean
    with tempfile.TemporaryDirectory() as folder:
        goal_file = compile_clean(statement, folder)
        # the judge only gets to read, so put both files in one place
        shutil.copy(proof_file, f"{folder}/proof.olean")
        args = ["--run", "Judge.lean", goal_file, f"{folder}/proof.olean", name]
        out = run_lean(args, "", timeout, folder)
    if out.returncode != 0 or not out.stdout:
        raise CheckerError(f"the judge crashed. {shorten(out.stderr.strip())}")
    return out.stdout.strip()


def check(name, statement, proof, helpers="", timeout=60):
    # statement is the theorem up to and including ":= by", proof is the tactics after it,
    # helpers are any lemmas the model wrote above it
    code = f"{HEADER}{helpers}\n\n{statement}\n{proof}\n"
    with tempfile.TemporaryDirectory() as folder:
        proof_file = f"{folder}/proof.olean"
        args = ["--stdin", "--json", "-o", proof_file]
        try:
            out = run_lean(args, code, timeout, folder, "--bind")
            # lean prints one json message per line
            lines = [x for x in out.stdout.splitlines() if x.startswith("{")]
            errors = [m for m in map(json.loads, lines) if m["severity"] == "error"]
            if errors:
                return fail(
                    "lean error",
                    [f"line {m['pos']['line']}: {m['data']}" for m in errors],
                    [show_error(code, m) for m in errors],
                )
            if "excessive memory" in out.stderr:
                return fail("out of memory", ["the proof used too much memory"])
            if out.returncode != 0:
                # some proofs crash lean, like ones with a huge power. but it could also be us, so
                # see if the theorem alone still works. 137 means something else killed lean
                crash = f"lean crashed. {shorten(out.stderr.strip())}"
                if out.returncode == 137:
                    raise CheckerError(f"lean was killed. {crash}")
                compile_clean(statement, folder)
                return fail("lean crashed", [crash.split("\n")[0]], [crash])
            verdict = judge(name, statement, proof_file, timeout)
        except subprocess.TimeoutExpired:
            return fail("timed out", [f"timed out after {timeout}s"])

    # only a full "axioms ..." line with nothing bad in it counts as a pass
    if verdict == "rejected":
        return fail("cheated", ["lean's core rejected the proof"])
    if verdict in ("missing", "changed"):
        return fail(
            "cheated",
            ["the code around the theorem cut it off or changed what it says"],
        )
    if verdict.split()[0] != "axioms":
        raise CheckerError(f"the judge said something strange: {shorten(verdict)}")
    bad = sorted(set(verdict.split()[1:]) - ALLOWED_AXIOMS)
    if bad:
        return fail(
            "cheated", [f"proof uses axioms that aren't allowed: {', '.join(bad)}"]
        )

    return {"ok": True, "reason": "passed", "errors": [], "feedback": ""}
