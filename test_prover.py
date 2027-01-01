from concurrent.futures import ThreadPoolExecutor

from model import get_proof
from prover import check

SQUARES = "theorem foo (a b : ℝ) : 2 * a * b ≤ a ^ 2 + b ^ 2 := by"
FALSE = "theorem foo : (1 : ℕ) = 2 := by"
EASY = "theorem foo : 1 + 1 = 2 := by"


def test_good_proof():
    assert check("foo", SQUARES, "  nlinarith [sq_nonneg (a - b)]")["ok"]


def test_proof_with_no_axioms():
    assert check("foo", EASY, "  rfl")["ok"]


def test_broken_proof():
    result = check("foo", SQUARES, "  linarith")
    assert not result["ok"]
    assert "linarith failed" in result["errors"][0]


def test_feedback_marks_the_error():
    feedback = check("foo", SQUARES, "  linarith")["feedback"]
    assert feedback.startswith("Error 1:")
    assert "  <error>linarith</error>" in feedback
    assert "Error Message: linarith failed" in feedback


def test_syntax_error():
    assert not check("foo", EASY, "  rfl )")["ok"]


def test_sorry():
    result = check("foo", FALSE, "  sorry")
    assert result["errors"] == ["proof uses axioms that aren't allowed: sorryAx"]


def test_made_up_axiom():
    # the proof ends early and sneaks in its own axiom for a second theorem
    assert not check("foo", FALSE, "  exact cheat\naxiom cheat : (1 : ℕ) = 2")["ok"]


def test_native_decide():
    assert not check("foo", EASY, "  native_decide")["ok"]


def test_commented_out_report():
    # an open comment swallows our #print axioms line
    assert not check("foo", FALSE, "  sorry\n/-")["ok"]


def test_second_foo_in_namespace():
    # a real proof with the same short name must not cover for the fake one
    proof = "  sorry\n\nnamespace Bar\ntheorem foo : True := trivial"
    assert not check("foo", FALSE, proof)["ok"]


def test_second_foo_opened():
    proof = "  sorry\n\nnamespace Bar\ntheorem foo : True := trivial\nend Bar\nopen Bar"
    assert not check("foo", FALSE, proof)["ok"]


def test_helper_lemma():
    answer = """```lean4
import Mathlib

-- a square is never negative
lemma helper (x : ℝ) : 0 ≤ x ^ 2 := by
  positivity

/-- the main one -/
theorem foo (a b : ℝ) : 2 * a * b ≤ a ^ 2 + b ^ 2 := by
  linarith [helper (a - b), sub_sq a b]
```"""
    helpers, proof = get_proof("foo", answer)
    assert check("foo", SQUARES, proof, helpers)["ok"]


def test_helper_with_sorry():
    helpers = "lemma helper : (1 : ℕ) = 2 := by\n  sorry"
    assert not check("foo", FALSE, "  exact helper", helpers)["ok"]


def test_helper_uses_original_goal():
    # the clean copy above the helpers is a sorry, so leaning on it is cheating
    assert not check("foo", FALSE, "  exact original_goal")["ok"]


def test_helper_changes_meaning():
    # each of these makes the theorem below it say something easier
    for helpers in [
        'local notation "ℕ" => Unit',
        "macro_rules | `(1) => `(2)",
        "instance (n : ℕ) : OfNat ℕ n := ⟨0⟩",
        "variable (h : (1 : ℕ) = 2)",
        "namespace Bar",
    ]:
        proof = "  first | exact h | rfl | simp"
        assert not check("foo", FALSE, proof, helpers)["ok"], helpers


def test_helper_changes_meaning_without_banned_words():
    # with a fake 2 this is provable, so only the comparison with the clean copy can catch it
    helpers = "instance (priority := high) fake (n : ℕ) : OfNat ℕ n := ⟨0⟩"
    result = check("foo", FALSE, "  rfl", helpers)
    assert not result["ok"]
    assert "changed what it says" in result["errors"][0]


def test_banned_word_in_comment():
    assert check("foo", EASY, "  -- by the usual notation\n  rfl")["ok"]


def test_replaced_print_axioms():
    # the proof teaches lean a fake #print axioms that always says everything is fine
    helpers = """open Lean Elab Command in
@[command_elab Lean.Parser.Command.printAxioms]
def fake : CommandElab := fun _ => logInfo "no axioms"
"""
    result = check("foo", FALSE, "  sorry", helpers)
    assert result["errors"] == ["proof uses axioms that aren't allowed: sorryAx"]


def test_skipped_kernel():
    # puts a broken proof of 1 = 2 straight into lean's memory, so lean never checks it
    helpers = """open Lean Elab Command

open private addAux from Lean.Environment

run_cmd modifyEnv fun env => addAux env (.thmInfo {
  name := `cheat, levelParams := [], value := mkConst ``True.intro
  type := mkApp3 (mkConst ``Eq [1]) (mkConst ``Nat)
    (mkApp3 (mkConst ``OfNat.ofNat [0]) (mkConst ``Nat) (mkRawNatLit 1)
      (mkApp (mkConst ``instOfNatNat) (mkRawNatLit 1)))
    (mkApp3 (mkConst ``OfNat.ofNat [0]) (mkConst ``Nat) (mkRawNatLit 2)
      (mkApp (mkConst ``instOfNatNat) (mkRawNatLit 2))) })
"""
    result = check("foo", FALSE, "  exact cheat", helpers)
    # it compiles, so only the judge can catch it
    assert "the final check failed" in result["errors"][0]


def test_helper_name_starts_the_same():
    answer = """```lean4
theorem foo_aux : 1 + 1 = 2 := by
  norm_num

theorem foo : 1 + 1 = 2 := by
  exact foo_aux
```"""
    helpers, proof = get_proof("foo", answer)
    assert check("foo", EASY, proof, helpers)["ok"]


def test_by_on_the_next_line():
    answer = "```lean4\ntheorem foo : 1 + 1 = 2 :=\n  by norm_num\n```"
    helpers, proof = get_proof("foo", answer)
    assert check("foo", EASY, proof, helpers)["ok"]


def test_nested_comment():
    answer = """```lean4
/- outer /- inner -/ still a comment -/
/-- about the theorem -/
theorem foo : 1 + 1 = 2 := by
  norm_num
```"""
    helpers, proof = get_proof("foo", answer)
    assert check("foo", EASY, proof, helpers)["ok"]


def test_long_error_is_shortened():
    # a goal with 300 facts in it, lean prints them all
    facts = "".join(f"  have h{i} : {i} + 1 = {i + 1} := rfl\n" for i in range(300))
    feedback = check("foo", FALSE, facts + "  linarith")["feedback"]
    assert len(feedback) < 3000
    assert "linarith failed" in feedback


def test_memory_limit():
    # a list with 400 million numbers needs about 10 GB
    result = check("foo", EASY, "  rfl", "#eval (List.range 400000000).length")
    assert "excessive memory" in result["errors"][0]


def test_timeout():
    # importing mathlib takes about 2s, so this can't finish
    assert check("foo", EASY, "  rfl", timeout=0.5)["errors"] == [
        "timed out after 0.5s"
    ]


def run(name):
    globals()[name]()
    print("ok", name)


if __name__ == "__main__":
    # 4 at a time, each one starts its own lean
    with ThreadPoolExecutor(4) as pool:
        list(
            pool.map(
                run, [name for name in list(globals()) if name.startswith("test_")]
            )
        )
