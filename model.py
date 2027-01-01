import json
import re
import urllib.request

from prover import HEADER, check, strip_comments

MODEL = "Goedel-LM/Goedel-Prover-V2-8B"
SERVER = "http://127.0.0.1:8017/v1/chat/completions"

# the exact wording goedel was trained on, so don't reword it
PROMPT = """Complete the following Lean 4 code:

```lean4
{}```

Before producing the Lean 4 code to formally prove the given theorem, provide a detailed proof plan outlining the main proof steps and strategies.
The plan should highlight key ideas, intermediate lemmas, and proof structures that will guide the construction of the final formal proof."""


def first_message(statement):
    # leave the proof as sorry and ask the model to fill it in
    return {"role": "user", "content": PROMPT.format(statement + "\n  sorry")}


def ask_model(messages, live=False):
    # messages is the chat so far, a list of {"role": "user" or "assistant", "content": text}.
    # the model itself runs in server/start.sh, which has to be on
    body = {
        "model": MODEL,
        "messages": messages,
        "max_tokens": 8192,
        "temperature": 1.0,
        "top_p": 0.95,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    request = urllib.request.Request(
        SERVER, json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    answer = ""
    usage = None
    # give up if the server goes quiet for 5 minutes
    with urllib.request.urlopen(request, timeout=300) as response:
        # the answer comes in small pieces, one "data: {...}" line each
        for line in response:
            if not line.startswith(b"data: {"):
                continue
            piece = json.loads(line[6:])
            if piece["choices"]:
                text = piece["choices"][0]["delta"].get("content") or ""
                answer += text
                if live:
                    print(text, end="", flush=True)
            # the last piece has the token counts
            usage = piece.get("usage")
    if usage is None:
        raise ConnectionError("the server stopped in the middle of an answer")
    return answer, usage["prompt_tokens"], usage["completion_tokens"]


def get_proof(name, answer):
    # the model often sketches first, so the real proof is in the last code block.
    # we take the lemmas above the theorem and the proof after ":= by", but never the
    # theorem itself, so the model can't change the question
    blocks = re.findall(r"```lean4?\n(.*?)```", answer, re.DOTALL)
    if not blocks or f"theorem {name}" not in blocks[-1]:
        return None
    above, theorem = blocks[-1].split(f"theorem {name}", 1)
    if ":= by" not in theorem:
        return None
    # our own header already has the imports and options
    lines = strip_comments(above).split("\n")
    helpers = "\n".join(
        x for x in lines if not x.startswith(("import ", "set_option "))
    )
    return helpers.strip(), theorem.split(":= by", 1)[1]


if __name__ == "__main__":
    name = "two_ab"
    statement = "theorem two_ab (a b : ℝ) : 2 * a * b ≤ a ^ 2 + b ^ 2 := by"

    print("\n--- the model is writing ---\n")
    answer, _, _ = ask_model([first_message(HEADER + statement)], live=True)

    print("\n--- checking with lean ---\n")
    found = get_proof(name, answer)
    if found is None:
        print("no proof found in the answer")
    else:
        helpers, proof = found
        print(check(name, statement, proof, helpers))
