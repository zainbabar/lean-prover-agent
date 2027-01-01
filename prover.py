import json
import os
import subprocess
from pathlib import Path

LEAN_DIR = Path(__file__).parent / "lean"
ELAN_BIN = Path.home() / ".elan" / "bin"

# the axioms normal mathlib proofs use. anything else (like sorryAx) means the proof is faked
ALLOWED_AXIOMS = {"propext", "Classical.choice", "Quot.sound"}


def lean_env():
    # ask lake where mathlib lives, so we can call lean directly
    env = os.environ.copy()
    env["PATH"] = f"{ELAN_BIN}:{env['PATH']}"
    out = subprocess.run(["lake", "env", "printenv", "LEAN_PATH"], cwd=LEAN_DIR, env=env,
                         capture_output=True, text=True, check=True)
    env["LEAN_PATH"] = out.stdout.strip()
    return env


ENV = lean_env()


def check(name, statement, proof, timeout=60):
    # statement is everything up to and including ":= by", proof is the tactics after it.
    # we join them ourselves so the model can't change the theorem
    code = f"{statement}\n{proof}\n\n#print axioms {name}\n"
    last_line = code.count("\n")

    try:
        out = subprocess.run(["lean", "--stdin", "--json"], input=code, cwd=LEAN_DIR, env=ENV,
                             capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"ok": False, "errors": [f"timed out after {timeout}s"]}

    # lean prints one json message per line
    messages = [json.loads(line) for line in out.stdout.splitlines() if line.startswith("{")]
    errors = [f"line {m['pos']['line']}: {m['data']}" for m in messages if m["severity"] == "error"]
    if errors:
        return {"ok": False, "errors": errors}

    # only trust the axiom report from our own line at the bottom
    report = [m["data"] for m in messages if m["pos"]["line"] == last_line]
    if out.returncode != 0 or not report:
        return {"ok": False, "errors": [f"lean gave no axiom report. {out.stderr.strip()}"]}

    # looks like: 'foo' depends on axioms: [propext, Quot.sound]
    axioms = set()
    if "depends on axioms:" in report[0]:
        axioms = set(report[0].split("[")[1].split("]")[0].replace(",", " ").split())
    bad = sorted(axioms - ALLOWED_AXIOMS)
    if bad:
        return {"ok": False, "errors": [f"proof uses axioms that aren't allowed: {', '.join(bad)}"]}

    return {"ok": True, "errors": []}
