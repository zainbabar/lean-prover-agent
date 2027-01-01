# tests for the retry loop with a fake model, so they don't need a gpu
# run with: uv run test_agent.py

import tempfile
from pathlib import Path

import agent

GOOD = "```lean4\ntheorem foo : 1 + 1 = 2 := by\n  rfl\n```"
WRONG = "```lean4\ntheorem foo : 1 + 1 = 2 := by\n  exact wrong_number_{}\n```"
SKETCH = "```lean4\ntheorem foo : 1 + 1 = 2 := by\n  sorry\n```\nand then"


def play(answers, mode="full"):
    # gives these answers one by one, and returns what the model saw each time
    seen = []

    def fake_model(server, messages, live):
        seen.append("\n".join(m["content"] for m in messages))
        text, tokens, finished = answers[len(seen) - 1]
        return text, 300, tokens, finished

    agent.ask_model = fake_model
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "out.json"
        statement = "theorem foo : 1 + 1 = 2 := by"
        attempts = agent.solve(
            {"name": "fake"}, "foo", statement, len(answers), mode, False, out
        )
    return attempts, seen


def wrong(i, tokens=1000):
    return WRONG.format(i), tokens, True


def test_full_remembers_everything():
    attempts, seen = play([wrong(1), wrong(2), (GOOD, 1000, True)])
    assert [a["ok"] for a in attempts] == [False, False, True]
    assert "wrong_number_1" in seen[2] and "wrong_number_2" in seen[2]


def test_latest_remembers_one():
    _, seen = play([wrong(1), wrong(2), wrong(3)], "latest")
    assert "wrong_number_1" not in seen[2] and "wrong_number_2" in seen[2]


def test_blind_remembers_nothing():
    _, seen = play([wrong(1), wrong(2), wrong(3)], "blind")
    assert seen[0] == seen[1] == seen[2]


def test_cut_off_answer():
    # the sketch has a sorry in it, but the real problem is that the answer never finished
    attempts, seen = play([(SKETCH, 9000, False), wrong(2)])
    assert attempts[0]["errors"] == ["ran out of room before finishing the proof"]
    assert seen[1] == seen[0]


def test_cut_off_after_a_good_proof():
    attempts, _ = play([(GOOD + "\nby the way", 9000, False)])
    assert attempts[0]["ok"]


def test_oldest_try_is_dropped_when_full():
    _, seen = play([wrong(1, 20000), wrong(2, 15000), wrong(3)])
    assert "wrong_number_1" not in seen[2] and "wrong_number_2" in seen[2]


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name)
