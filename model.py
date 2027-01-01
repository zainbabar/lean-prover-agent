import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from prover import HEADER, check

MODEL = "Goedel-LM/Goedel-Prover-V2-8B"
SAMPLING = {"temperature": 1.0, "top_p": 0.95}
# give up when the server says nothing for this many seconds. when its memory is full it pauses
# some answers until another one is done, and that can take a whole answer
QUIET = {"gx10": 60 * 60, "modal": 10 * 60}
MODAL_PASSWORD = Path.home() / ".config" / "lean-prover" / "modal_token.json"

# the exact wording goedel was trained on, so don't reword it
PROMPT = """Complete the following Lean 4 code:

```lean4
{}```

Before producing the Lean 4 code to formally prove the given theorem, provide a detailed proof plan outlining the main proof steps and strategies.
The plan should highlight key ideas, intermediate lemmas, and proof structures that will guide the construction of the final formal proof."""


def first_message(statement):
    # leave the proof as sorry and ask the model to fill it in
    return {"role": "user", "content": PROMPT.format(statement + "\n  sorry")}


def connect(name):
    # the model runs on one of two servers, and both get the same requests.
    # gx10: free, started by hand with server/start.sh
    # modal: a rented h100, turns itself on and off. see server/modal_server.py
    if name == "gx10":
        return {"name": name, "url": "http://127.0.0.1:8017", "headers": {}}
    if name != "modal":
        sys.exit(f"there's no server called {name}, pick gx10 or modal")
    import modal  # only needed here, and slow to load

    url = modal.Server.from_name("lean-prover", "Server").get_url()
    password = json.loads(MODAL_PASSWORD.read_text())
    headers = {k: password[k] for k in ["Modal-Key", "Modal-Secret"]}
    return {"name": name, "url": url, "headers": headers}


def send(server, path, body=None):
    headers = {"Content-Type": "application/json", **server["headers"]}
    data = json.dumps(body).encode() if body else None
    request = urllib.request.Request(server["url"] + path, data, headers)
    start = time.time()
    while True:
        try:
            return urllib.request.urlopen(request, timeout=QUIET[server["name"]])
        except urllib.error.HTTPError as error:
            # 503 means the rented gpu is still waking up. asking is what wakes it
            if error.code != 503 or time.time() - start > 15 * 60:
                raise
            time.sleep(3)


def wake_up(server):
    if server["name"] == "modal":
        print("waking up the rented gpu, this can take about 2 minutes")
    try:
        send(server, "/health").close()
    except urllib.error.HTTPError:
        raise
    except urllib.error.URLError:
        if server["name"] != "gx10":
            raise
        sys.exit("can't reach the model. is server/start.sh running?")


def count_tokens(server, messages):
    # how much of the window this chat takes up, counted by the server itself
    body = {"model": MODEL, "messages": messages, "add_generation_prompt": True}
    with send(server, "/tokenize", body) as response:
        return json.load(response)["count"]


def ask_model(server, messages, live=False):
    # messages is the chat so far, a list of {"role": "user" or "assistant", "content": text}.
    # there's no max_tokens, so an answer can use all the room that's left in the window
    body = {
        "model": MODEL,
        "messages": messages,
        **SAMPLING,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    answer = ""
    usage = None
    finished = False
    with send(server, "/v1/chat/completions", body) as response:
        # the answer comes in small pieces, one "data: {...}" line each
        for line in response:
            if not line.startswith(b"data: {"):
                continue
            piece = json.loads(line[6:])
            if "error" in piece:
                raise ConnectionError(f"the server broke: {piece['error']}")
            if piece["choices"]:
                text = piece["choices"][0]["delta"].get("content") or ""
                answer += text
                # "stop" means it was done, "length" means it ran out of room
                finished = piece["choices"][0]["finish_reason"] == "stop"
                if live:
                    print(text, end="", flush=True)
            # the last piece has the token counts
            usage = piece.get("usage")
    if usage is None:
        raise ConnectionError("the server stopped in the middle of an answer")
    return answer, usage["prompt_tokens"], usage["completion_tokens"], finished


def get_proof(name, answer):
    # the model often sketches first, so the real proof is in the last code block.
    # we take the lemmas above the theorem and the proof after ":= by", but never the
    # theorem itself, so the model can't change the question
    blocks = re.findall(r"```lean4?[ \t]*\r?\n(.*?)```", answer, re.DOTALL)
    if not blocks:
        return None
    # the name has to end there, so a helper called foo_aux isn't mistaken for foo
    # it can also be a lemma, or have tags like @[simp] in front. those go, our theorem has none
    start = rf"^(?:@\[[^\]]*\]\s*)*(?:theorem|lemma)\s+{name}(?![\w'.])"
    parts = re.split(start, blocks[-1], maxsplit=1, flags=re.MULTILINE)
    if len(parts) < 2:
        return None
    above, theorem = parts
    proof = re.split(r":=", theorem, maxsplit=1)
    if len(proof) < 2:
        return None
    # our theorem ends in "by", so a proof that doesn't start with one needs an exact
    proof, had_by = re.subn(r"^\s*by\b", "", proof[1])
    if not had_by:
        proof = f"\n  exact {proof.lstrip()}"
    # the description right above the theorem has nothing to describe once we cut it here
    above = re.sub(r"/--((?!-/).)*-/\s*$", "", above, flags=re.DOTALL)
    # our own header already has the imports and the time limit
    ours = ("import ", "set_option maxHeartbeats ")
    helpers = [x for x in above.split("\n") if not x.startswith(ours)]
    return "\n".join(helpers).strip(), proof


if __name__ == "__main__":
    name = "two_ab"
    statement = "theorem two_ab (a b : ℝ) : 2 * a * b ≤ a ^ 2 + b ^ 2 := by"

    server = connect("gx10")
    wake_up(server)
    print("\n--- the model is writing ---\n")
    answer, _, _, _ = ask_model(server, [first_message(HEADER + statement)], live=True)

    print("\n--- checking with lean ---\n")
    found = get_proof(name, answer)
    if found is None:
        print("no proof found in the answer")
    else:
        helpers, proof = found
        print(check(name, statement, proof, helpers))
