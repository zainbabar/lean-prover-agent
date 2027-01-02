# finds the broken or slow steps in a failed proof.
# the model writes proofs as a list of "have name : fact := by ..." steps. patch mode keeps the
# ones that work, cuts out the ones that don't, and asks the model for just those. and when a proof
# times out, every mode gets told which step was the slow one

import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor

from prover import HEADER, run_lean, show_error

# a step that takes longer than this by itself is slow. most take a second or two
SLOW = 20

# extract_goal prints a step as a theorem, but the plain version can lose types. a number that
# should be real can come back as a natural number. so if that one doesn't fit, show more types
SHOW_TYPES = ["", "set_option pp.numericTypes true in "]


def compile_code(code, timeout=60):
    # every message lean has about this code, or None if it crashed or took too long
    try:
        out = run_lean(["--stdin", "--json"], code, timeout)
    except subprocess.TimeoutExpired:
        return None
    lines = [x for x in out.stdout.splitlines() if x.startswith("{")]
    messages = [json.loads(x) for x in lines]
    errors = [m for m in messages if m["severity"] == "error"]
    if out.returncode != 0 and not errors:
        return None
    return messages


def step_at(lines, first):
    # where the "have ... : fact := by" that starts on this line ends, or None if there isn't one
    found = re.match(r"(\s*(?:[·.]\s*|\|[^=]*=>\s*)?)have\b", lines[first])
    if not found:
        return None
    # everything indented further than the have belongs to it
    indent = len(found[1])
    end = first + 1
    while end < len(lines):
        text = lines[end].strip()
        here = len(lines[end]) - len(lines[end].lstrip())
        if text and here <= indent and not text.startswith("<;>"):
            break
        end += 1
    while not lines[end - 1].strip():
        end -= 1
    fact, _, proof = "\n".join(lines[first:end]).partition(":=")
    # without its own fact and "by" there's nothing to prove separately
    names_a_fact = ":" in re.sub(r"[(\[{][^)\]}]*[)\]}]", "", fact)
    return end if names_a_fact and re.match(r"\s*by\b", proof) else None


def find_step(lines, row, cuts):
    # the smallest step around this line that isn't cut out yet, as (first line, line after it)
    for first in range(row, -1, -1):
        end = step_at(lines, first)
        if end and end > row and (first, end) not in cuts:
            return first, end
    return None


def steps_between(lines, first, last):
    # the steps in this part, without the ones inside them
    steps = []
    while first < last:
        end = step_at(lines, first)
        if end:
            steps.append((first, end))
        first = end or first + 1
    return steps


def fill(lines, cuts, write):
    # the proof with write(i) in place of the i-th cut, and where every new line came from
    new, came_from = [], []
    row = 0
    for number, (first, end) in enumerate(cuts, start=1):
        new += lines[row:first]
        came_from += range(row, first)
        fact = "\n".join(lines[first:end]).partition(":=")[0].rstrip() + " := by"
        indent = " " * (lines[first].index("have") + 2)
        inside = fact.split("\n") + [indent + x for x in write(number).split("\n")]
        new += inside
        came_from += [first] * len(inside)
        row = end
    return "\n".join(new + lines[row:]), [*came_from, *range(row, len(lines))]


def join(pieces, proofs, helpers):
    # every proven piece goes above the theorem, in its own namespace so their names can't clash.
    # they go above the helpers too, because each one has to work without them
    parts = [
        f"namespace piece_{i}\n{above}\n{piece['statement']}\n{proof}\nend piece_{i}"
        for i, (piece, (above, proof)) in enumerate(zip(pieces, proofs), start=1)
    ]
    return "\n\n".join([*parts, helpers])


def make_plan(name, statement, helpers, proof, errors):
    # errors are the ones from check, like "line 12: linarith failed". returns None if we can't
    # cut this proof up. otherwise the pieces to prove, and the proof that puts them together
    lines = proof.split("\n")
    above = f"{HEADER}{helpers}\n\n{statement}\n"
    offset = above.count("\n")
    came_from = range(len(lines))
    problems = [(int(re.match(r"line (\d+)", e)[1]), e) for e in errors]

    # cut out every step with an error, then see if the rest works. if not, cut more
    cuts = []
    for _ in range(6):
        before = cuts
        for row, text in problems:
            row -= offset + 1
            if not 0 <= row < len(came_from):
                return None  # it's in a helper, not in the proof
            row = came_from[row]
            if any(a <= row < b for a, b in cuts if (a, b) not in before):
                continue  # we just cut that part out
            step = find_step(lines, row, cuts)
            if step is None:
                return None
            # a bigger step swallows the ones inside it
            cuts = [c for c in cuts if not (step[0] <= c[0] and c[1] <= step[1])]
            cuts = sorted([*cuts, step])
            if "maximum number of heartbeats" in text:
                break  # out of time, so everything after this fails too, even if it's fine
        code, came_from = fill(lines, cuts, lambda i: "sorry")
        messages = compile_code(above + code + "\n")
        if messages is None:
            return None
        problems = [
            (m["pos"]["line"], m["data"]) for m in messages if m["severity"] == "error"
        ]
        if not problems:
            break
    else:
        return None

    for types in SHOW_TYPES:
        # lean writes out each missing step as a theorem, with everything known at that point
        def print_step(i, types=types):
            return f"{types}extract_goal * using {name}_step{i}\nsorry"

        code, _ = fill(lines, cuts, print_step)
        found = {}
        for m in compile_code(above + code + "\n") or []:
            text = re.match(
                rf"theorem ({name}_step\d+) .*:= sorry$", m["data"], re.DOTALL
            )
            if text:
                found[text[1]] = m["data"].removesuffix("sorry") + "by"
        names = [f"{name}_step{i}" for i in range(1, len(cuts) + 1)]
        if set(found) != set(names):
            continue
        pieces = [{"name": n, "statement": found[n]} for n in names]

        # the important part: if every piece were proven, would the whole proof work?
        def use(i):
            return f"apply piece_{i}.{name}_step{i} <;> assumption"

        code, _ = fill(lines, cuts, use)
        unproven = [("", "  sorry")] * len(pieces)
        parts = HEADER + join(pieces, unproven, "")
        whole = f"{HEADER}{join(pieces, unproven, helpers)}\n\n{statement}\n{code}\n"
        messages = compile_code(whole)
        if messages is None or any(m["severity"] == "error" for m in messages):
            continue

        # a piece that's really the whole problem again doesn't make anything smaller
        for i in range(1, len(pieces) + 1):
            again = compile_code(f"{parts}\n\n{statement}\n  {use(i)}\n")
            if again and not any(m["severity"] == "error" for m in again):
                return None
        return {"pieces": pieces, "helpers": helpers, "proof": code}
    return None


def finish(plan, proofs):
    # the whole proof, with the proven pieces in place. proofs is a list of (helpers, proof)
    return join(plan["pieces"], proofs, plan["helpers"]), plan["proof"]


def find_slow(statement, helpers, proof, slots):
    # why did this proof time out? lean doesn't say, so put sorry in every step and bring them back
    # one at a time. a step that's still slow by itself gets opened up the same way.
    # returns (errors, feedback) like fail wants them, or None if no single step is to blame.
    # slots limits how many copies of lean run at once
    lines = proof.split("\n")
    above = f"{HEADER}{helpers}\n\n{statement}\n"

    def run(cuts, timeout):
        code, came_from = fill(lines, sorted(cuts), lambda i: "sorry")
        with slots:
            return compile_code(above + code + "\n", timeout), came_from

    def search(first, last, others):
        # the slow parts between these lines, with the steps in others left out
        steps = steps_between(lines, first, last)
        if not steps or run(others + steps, SLOW)[0] is None:
            return None  # what's left is slow without any of them
        with ThreadPoolExecutor(4) as pool:
            rest = [others + [x for x in steps if x != step] for step in steps]
            done = list(pool.map(lambda cuts: run(cuts, SLOW)[0], rest))
        slow = []
        for step, cuts, messages in zip(steps, rest, done):
            if messages is None:
                # is it something inside this step, or the step itself?
                slow += search(step[0] + 1, step[1], cuts) or [step]
        return slow

    slow = search(0, len(lines), [])
    if slow == []:
        return None
    hidden, came_from = [], []
    if slow is None:
        # not in a step, so it's whatever comes after them
        steps = steps_between(lines, 0, len(lines))
        start = steps[-1][1] if steps else 0
        while start < len(lines) and not lines[start].strip():
            start += 1
        if start == len(lines):
            return None
        slow = [(start, len(lines))]
    else:
        # the timeout also hid every other error, so get those too
        messages, came_from = run(slow, 60)
        hidden = [m for m in messages or [] if m["severity"] == "error"]

    offset = above.count("\n")
    problems = []
    for first, end in slow:
        while not lines[end - 1].strip():
            end -= 1
        column = len(lines[first]) - len(lines[first].lstrip())
        spot = {"line": first + offset + 1, "column": column}
        stop = {"line": end + offset, "column": len(lines[end - 1])}
        text = (
            f"timed out. The proof took more than 60 seconds, and this part is why: it "
            f"takes more than {SLOW} seconds by itself."
        )
        problems.append({"pos": spot, "endPos": stop, "data": text})
    for m in hidden:
        # these lines moved when we cut, so point at the original ones
        spots = [m["pos"], m["endPos"] or m["pos"]]
        rows = [spot["line"] - offset - 1 for spot in spots]
        if not all(0 <= row < len(came_from) for row in rows):
            continue
        real = [
            {"line": came_from[row] + offset + 1, "column": spot["column"]}
            for row, spot in zip(rows, spots)
        ]
        problems.append({"pos": real[0], "endPos": real[1], "data": m["data"]})
    code = f"{above}{proof}\n"
    return (
        [f"line {m['pos']['line']}: {m['data']}" for m in problems],
        [show_error(code, m) for m in problems],
    )
