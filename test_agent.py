# tests for the retry loop with a fake model, so they don't need a gpu
# run with: uv run test_agent.py

import io
import json
import tempfile
from pathlib import Path

import agent
import model

GOOD = "```lean4\ntheorem foo : 1 + 1 = 2 := by\n  rfl\n```"
WRONG = "```lean4\ntheorem foo : 1 + 1 = 2 := by\n  exact wrong_number_{}\n```"
SKETCH = "```lean4\ntheorem foo : 1 + 1 = 2 := by\n  sorry\n```\nand then"


def play(write, modes=("full",), tries=3, tokens=1000):
    # write(n) gives the nth answer. returns the saved tries, and what the model saw each time
    seen = []

    def fake_model(server, messages, live):
        seen.append("\n".join(m["content"] for m in messages))
        text, finished = write(len(seen))
        return text, 300, 1000, finished

    agent.ask_model = fake_model
    agent.count_tokens = lambda server, messages: tokens * len(messages)
    with tempfile.TemporaryDirectory() as folder:
        statement = "theorem foo : 1 + 1 = 2 := by"
        attempts = {mode: [] for mode in modes}
        agent.solve({"name": "gx10"}, "foo", statement, tries, attempts, False, folder)
        files = Path(folder).glob("*.json")
        saved = {f.stem.split("_")[-1]: json.loads(f.read_text()) for f in files}
    return saved, seen


def wrong(n):
    return WRONG.format(n), True


def test_full_remembers_everything():
    saved, seen = play(lambda n: (GOOD, True) if n == 3 else wrong(n))
    assert [a["ok"] for a in saved["full"]] == [False, False, True]
    assert "wrong_number_1" in seen[2] and "wrong_number_2" in seen[2]
    assert saved["full"][2]["saw"] == [1, 2]


def test_latest_remembers_one():
    saved, seen = play(wrong, ["latest"])
    assert "wrong_number_1" not in seen[2] and "wrong_number_2" in seen[2]
    assert saved["latest"][2]["saw"] == [2]


def test_blind_remembers_nothing():
    _, seen = play(wrong, ["blind"])
    assert seen[0] == seen[1] == seen[2]


def test_modes_share_the_same_start():
    # full and latest send the same thing on tries 1 and 2, so those are only asked once
    saved, seen = play(wrong, ["full", "latest"], tries=4)
    full, latest = saved["full"], saved["latest"]
    assert len(seen) == 6
    assert [a["answer"] for a in full[:2]] == [a["answer"] for a in latest[:2]]
    assert full[2]["answer"] != latest[2]["answer"]


def test_blind_only_shares_the_first_try():
    saved, seen = play(wrong, ["full", "latest", "blind"], tries=4)
    assert len(seen) == 1 + 2 + 3 + 3
    assert saved["blind"][0]["answer"] == saved["full"][0]["answer"]
    assert saved["blind"][1]["answer"] != saved["full"][1]["answer"]


def test_cut_off_answer():
    # the sketch has a sorry in it, but the real problem is that the answer never finished
    saved, seen = play(lambda n: (SKETCH, False), tries=2)
    assert saved["full"][0]["reason"] == "no room"
    assert seen[1] == seen[0]


def test_cut_off_after_a_good_proof():
    saved, _ = play(lambda n: (GOOD + "\nby the way", False), tries=1)
    assert saved["full"][0]["ok"]


def test_oldest_try_is_dropped_when_full():
    # every message counts as 9000 tokens, so only one try (two messages) fits next to the problem
    saved, seen = play(wrong, tokens=9000)
    assert "wrong_number_1" not in seen[2] and "wrong_number_2" in seen[2]
    assert saved["full"][2]["saw"] == [2]


def test_server_error_in_the_middle():
    # the server can say sorry halfway through an answer, that isn't a wrong proof
    model.send = lambda *args: io.BytesIO(b'data: {"error": {"message": "broke"}}\n\n')
    try:
        model.ask_model({"name": "gx10"}, [])
    except ConnectionError as error:
        assert "broke" in str(error)
        return
    raise AssertionError("should have stopped")


def test_stopped_run_is_reported():
    def broken(n):
        if n == 2:
            raise ConnectionError("server died")
        return wrong(n)

    with tempfile.TemporaryDirectory() as folder:
        agent.ask_model = lambda server, messages, live: (*wrong(1)[:1], 300, 10, True)
        agent.count_tokens = lambda server, messages: 1
        good = {"foo": "theorem foo : 1 + 1 = 2 := by"}
        assert agent.run_all({"name": "gx10"}, good, 1, ["full"], folder)
        agent.ask_model = lambda *args: broken(2)
        assert not agent.run_all({"name": "gx10"}, good, 1, ["full"], folder)
        results = json.loads((Path(folder) / "results.json").read_text())
        assert results["foo"]["full"].startswith("stopped")


def test_finished_is_saved():
    saved, _ = play(lambda n: (GOOD, n == 2), tries=1)
    assert saved["full"][0]["finished"] is False


def test_problems_that_end_together():
    # they all write results.json, and nothing may get lost or crash
    def solved(server, name, statement, tries, attempts, live, folder):
        for done in attempts.values():
            done.append({"ok": True, "repeat_of": None})

    real, agent.solve = agent.solve, solved
    try:
        with tempfile.TemporaryDirectory() as folder:
            problems = {f"p{i}": "" for i in range(50)}
            assert agent.run_all({"name": "modal"}, problems, 1, ["full"], folder)
            results = json.loads((Path(folder) / "results.json").read_text())
            assert len(results) == 50
    finally:
        agent.solve = real


def test_server_error_keeps_what_is_solved():
    # full solves it on try 3, then the server dies while latest is on try 4
    def model(server, messages, live):
        if len(messages) == 5:
            return GOOD, 300, 10, True
        asked.append(1)
        if len(asked) == 4:
            raise ConnectionError("server died")
        return wrong(len(asked))[0], 300, 10, True

    asked = []
    agent.ask_model = model
    agent.count_tokens = lambda server, messages: 1
    with tempfile.TemporaryDirectory() as folder:
        problems = {"foo": "theorem foo : 1 + 1 = 2 := by"}
        modes = ["full", "latest"]
        assert not agent.run_all({"name": "gx10"}, problems, 4, modes, folder)
        results = json.loads((Path(folder) / "results.json").read_text())
    assert results["foo"]["full"] == "solved on try 3"
    assert results["foo"]["latest"].startswith("stopped")


def test_repeated_proof_is_counted():
    # try 3 is try 1 again, with a comment and other spacing
    def write(n):
        if n == 3:
            text = WRONG.format(1).replace("  exact", "  -- again\n    exact")
            return text, True
        return wrong(n)

    for mode in ["full", "blind"]:
        saved, _ = play(write, [mode])
        assert [a["repeat_of"] for a in saved[mode]] == [None, None, 1]


def test_restart_forgets_after_a_repeat():
    # try 3 repeats try 2, so try 4 starts over and try 5 only sees try 4
    saved, seen = play(lambda n: wrong(2 if n == 3 else n), ["restart"], tries=5)
    assert [a["saw"] for a in saved["restart"]] == [[], [1], [1, 2], [], [4]]
    assert seen[3] == seen[0]
    # it's a new conversation, so the rounds count from 0 again
    assert "(Round 0)" in seen[4] and "wrong_number_4" in seen[4]


def test_restart_is_full_until_a_repeat():
    # no repeats, so they never split and every try is only asked once
    saved, seen = play(wrong, ["full", "restart"], tries=4)
    assert len(seen) == 4
    assert saved["restart"][3]["saw"] == [1, 2, 3]
    # with a repeat on try 3 they share three tries, then split
    _, seen = play(lambda n: wrong(2 if n == 3 else n), ["full", "restart"], tries=4)
    assert len(seen) == 5


def test_no_proof_is_not_a_repeat():
    saved, _ = play(lambda n: ("I don't know", True))
    assert [a["repeat_of"] for a in saved["full"]] == [None, None, None]


def test_shared_try_is_compared_per_mode():
    # full and latest split on try 3 and both get cut off, so they share try 4 from scratch.
    # only the mode that wrote that proof before has repeated itself
    def write(n):
        if n in (3, 4):
            return WRONG.format(n) + "\nand then", False
        return wrong(3 if n == 5 else n)

    saved, seen = play(write, ["full", "latest"], tries=4)
    assert len(seen) == 5
    repeats = [saved[mode][3]["repeat_of"] for mode in ["full", "latest"]]
    assert sorted(repeats, key=str) == [3, None]


def test_false_problems_are_skipped():
    valid = {"good": "a", "aime_1984_p5": "b"}
    assert agent.pick([], True, valid) == {"good": "a"}
    assert agent.pick(["good"], False, valid) == {"good": "a"}
    # false, not there, nothing given, and both given
    for names, everything in [
        (["aime_1984_p5"], False),
        (["nope"], False),
        ([], False),
        (["good"], True),
    ]:
        try:
            agent.pick(names, everything, valid)
        except ValueError:
            continue
        raise AssertionError(f"should have refused {names}, {everything}")


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name)
