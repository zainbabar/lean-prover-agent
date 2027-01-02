# tests for patch mode, with a fake model. run with: uv run test_patch.py

import threading
from concurrent.futures import ThreadPoolExecutor

import agent
from patch import find_slow, make_plan
from prover import HEADER, check, fail

NAME = "foo"
STATEMENT = "theorem foo (n : ℕ) (hn : 2 < n) : n * n + n > 11 := by"
# the plan is fine, but both steps are broken
BROKEN = """
  have h₁ : n * n ≥ 9 := by
    exact wrong_one
  have h₂ : n ≥ 3 := by
    exact wrong_two
  omega"""
ONE = "  have := Nat.mul_le_mul hn hn\n  omega"
TWO = "  omega"


def answer(theorem, proof, above=""):
    return f"```lean4\n{above}\n{theorem} := by\n{proof}\n```"


def whole(proof=BROKEN):
    return answer("theorem foo (n : ℕ) (hn : 2 < n) : n * n + n > 11", proof)


def play(answers, modes=("patch",)):
    # gives the answers in order. returns the saved tries, and what the model saw each time
    seen = []

    def fake_model(server, messages, live):
        seen.append("\n".join(m["content"] for m in messages))
        return answers[len(seen) - 1], 300, 1000, True

    attempts = {mode: [] for mode in modes}
    real = agent.ask_model, agent.count_tokens, agent.save
    agent.ask_model, agent.count_tokens = fake_model, lambda server, messages: 1
    agent.save = lambda path, data: None
    try:
        tries = len(answers)
        agent.solve({"name": "gx10"}, NAME, STATEMENT, tries, attempts, False, "")
    finally:
        agent.ask_model, agent.count_tokens, agent.save = real
    return attempts, seen


def plan_for(statement, proof):
    result = check(NAME, statement, proof)
    assert result["reason"] == "lean error", result
    return make_plan(NAME, statement, "", proof, result["errors"])


def test_pieces_are_solved_and_joined():
    # both pieces use a helper with the same name, which may not clash.
    # the first piece fails once and gets its error back
    helper = "lemma aux : 1 + 1 = 2 := by rfl"
    attempts, seen = play(
        [
            whole(),
            answer("theorem foo_step1", "  exact wrong_again"),
            answer("theorem foo_step1", ONE, helper),
            answer("theorem foo_step2", TWO, helper),
        ]
    )
    done = attempts["patch"]
    reasons = [a["reason"] for a in done]
    assert reasons == ["lean error", "lean error", "piece passed", "passed"]
    assert [a["ok"] for a in done] == [False, False, False, True]
    assert [a["piece"] for a in done] == [None, 1, 1, 2]
    # a piece never sees the broken proof, only its own tries
    assert "foo_step1" in seen[1] and "wrong_one" not in seen[1]
    assert "wrong_again" in seen[2] and done[2]["saw"] == [2]
    assert "foo_step2" in seen[3] and "wrong" not in seen[3]
    # and what we saved really is a proof of the original theorem
    final = done[-1]["whole"]
    assert check(NAME, STATEMENT, final["proof"], final["helpers"])["ok"]


def test_sorry_in_a_piece_is_not_a_pass():
    attempts, _ = play([whole(), answer("theorem foo_step1", "  sorry"), whole()])
    assert attempts["patch"][1]["reason"] == "cheated"
    assert not attempts["patch"][1]["piece_ok"]


def test_gives_up_on_a_piece():
    wrong = [answer("theorem foo_step1", f"  exact wrong_{i}") for i in range(4)]
    attempts, seen = play([whole(), *wrong, whole("  omega"), whole("  simp")])
    assert [a["piece"] for a in attempts["patch"]] == [None, 1, 1, 1, 1, None, None]
    # starts over with just the problem
    assert seen[5] == seen[0]


def test_piece_restarts_when_it_repeats():
    wrong = answer("theorem foo_step1", "  exact wrong_0")
    attempts, seen = play([whole(), wrong, wrong, answer("theorem foo_step1", ONE)])
    assert attempts["patch"][2]["repeat_of"] == 2
    assert seen[3] == seen[1]
    assert attempts["patch"][3]["piece_ok"]


def test_too_many_pieces_for_the_tries_left():
    attempts, _ = play([whole(), whole()])
    assert attempts["patch"][0]["plan"] is None


def test_shares_the_first_try():
    attempts, seen = play([whole()], ["full", "patch"])
    assert len(seen) == 1
    assert "plan" not in attempts["full"][0]


def test_step_inside_a_cut_step():
    # the first error is in the big step itself, the second in a small one inside it
    proof = """
  have h₁ : n * n ≥ 9 := by
    have h₃ : n * n ≥ 9 ∧ True := by
      constructor
      exact wrong_one
      have h₄ : True := by
        exact wrong_two
      exact h₄
    exact h₃.1
  have h₂ : n ≥ 3 := by omega
  omega"""
    plan = plan_for(STATEMENT, proof)
    assert len(plan["pieces"]) == 1


def test_piece_keeps_its_types():
    # written out plainly, this step turns into one about natural numbers
    statement = "theorem foo (k : ℕ) : (k : ℝ) - 1 < k := by"
    proof = """
  have h : (k : ℝ) - 1 < k ∧ (k : ℝ) + 1 > 0 := by
    exact wrong
  exact h.1"""
    plan = plan_for(statement, proof)
    assert "ℝ" in plan["pieces"][0]["statement"]


def test_same_problem_again_is_not_a_piece():
    proof = "\n  have h : n * n + n > 11 := by\n    exact wrong\n  exact h"
    assert plan_for(STATEMENT, proof) is None


def slow_parts(proof):
    found = find_slow(STATEMENT, "", proof, threading.Semaphore(4))
    if found is None:
        return None
    # the line of our own code that each error points at
    lines = f"{HEADER}\n\n{STATEMENT}\n{proof}".split("\n")
    at = [
        lines[int(e.split(":")[0].removeprefix("line ")) - 1].strip() for e in found[0]
    ]
    return at, found[1]


def test_finds_the_slow_step():
    # the slow one is inside another step, and the timeout hid a normal error further down
    at, feedback = slow_parts("""
  have h₁ : n * n ≥ 9 := by
    have h₃ : 1 + 1 = 2 := by
      sleep 60000
      rfl
    have := Nat.mul_le_mul hn hn
    omega
  have h₂ : n ≥ 3 := by
    exact wrong_two
  omega""")
    assert at == ["have h₃ : 1 + 1 = 2 := by", "exact wrong_two"]
    assert "<error>have h₃" in feedback[0] and "timed out" in feedback[0]
    assert "<error>wrong_two</error>" in feedback[1]


def test_slow_part_after_the_steps():
    at, _ = slow_parts("\n  have h₂ : n ≥ 3 := by omega\n  sleep 60000\n  omega")
    assert at == ["sleep 60000"]


def test_nothing_is_slow():
    assert slow_parts("\n  have h₂ : n ≥ 3 := by omega\n  nlinarith") is None


def test_model_is_told_what_was_slow():
    # the checker says it timed out, and we say which step. then patch can cut that step out
    real = agent.check, agent.find_slow
    line = HEADER.count("\n") + 2 + 1 + 3
    slow = [f"line {line}: timed out"], ["<error>have h₁</error> is slow"]
    agent.check = lambda *args: fail("timed out", ["timed out after 60s"])
    agent.find_slow = lambda *args: slow
    try:
        full, seen = play([whole(), whole()], ["full"])
        patch, _ = play([whole(), whole(), whole()])
    finally:
        agent.check, agent.find_slow = real
    assert full["full"][0]["reason"] == "timed out"
    assert "<error>have h₁</error> is slow" in seen[1]
    assert patch["patch"][0]["plan"]


if __name__ == "__main__":
    tests = {k: v for k, v in globals().items() if k.startswith("test_")}
    with ThreadPoolExecutor(3) as pool:
        # the ones with a fake model swap parts of agent.py, so those can't run together
        alone = [k for k, test in tests.items() if "play" in test.__code__.co_names]
        rest = {k: pool.submit(tests[k]) for k in tests if k not in alone}
        for name in alone:
            tests[name]()
            print("ok", name)
        for name, test in rest.items():
            test.result()
            print("ok", name)
