from prover import check

SQUARES = "import Mathlib\n\ntheorem foo (a b : ℝ) : 2 * a * b ≤ a ^ 2 + b ^ 2 := by"
FALSE = "import Mathlib\n\ntheorem foo : (1 : ℕ) = 2 := by"
EASY = "import Mathlib\n\ntheorem foo : 1 + 1 = 2 := by"


def test_good_proof():
    assert check("foo", SQUARES, "  nlinarith [sq_nonneg (a - b)]") == {"ok": True, "errors": []}


def test_proof_with_no_axioms():
    assert check("foo", EASY, "  rfl")["ok"]


def test_broken_proof():
    result = check("foo", SQUARES, "  linarith")
    assert not result["ok"]
    assert result["errors"][0].startswith("line 4: linarith failed")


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


def test_timeout():
    # importing mathlib takes about 2s, so this can't finish
    assert check("foo", EASY, "  rfl", timeout=0.5)["errors"] == ["timed out after 0.5s"]


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name)
