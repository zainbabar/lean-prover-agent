import re

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer, TextStreamer

from prover import HEADER, check

MODEL = "Goedel-LM/Goedel-Prover-V2-8B"

# the exact wording goedel was trained on, so don't reword it
PROMPT = """Complete the following Lean 4 code:

```lean4
{}```

Before producing the Lean 4 code to formally prove the given theorem, provide a detailed proof plan outlining the main proof steps and strategies.
The plan should highlight key ideas, intermediate lemmas, and proof structures that will guide the construction of the final formal proof."""


def load_model():
    # the tokenizer turns text into numbers and back, the model predicts the next number
    tokenizer = AutoTokenizer.from_pretrained(MODEL)
    # use_kernels swaps in faster gpu code for a few layers, about 5% quicker here
    model = AutoModelForCausalLM.from_pretrained(
        MODEL, dtype=torch.bfloat16, device_map="cuda", use_kernels=True
    )
    return tokenizer, model


def first_message(statement):
    # leave the proof as sorry and ask the model to fill it in
    return {"role": "user", "content": PROMPT.format(statement + "\n  sorry")}


def ask_model(tokenizer, model, messages):
    # messages is the chat so far, a list of {"role": "user" or "assistant", "content": text}
    text = tokenizer.apply_chat_template(
        messages, tokenize=False, add_generation_prompt=True
    )
    inputs = tokenizer(text, return_tensors="pt").to("cuda")
    prompt_tokens = inputs["input_ids"].shape[1]

    # the streamer prints the answer live as it's written
    streamer = TextStreamer(tokenizer, skip_prompt=True)
    output = model.generate(
        **inputs,
        max_new_tokens=8192,
        do_sample=True,
        temperature=1.0,
        top_p=0.95,
        top_k=0,
        streamer=streamer,
    )

    # the output starts with our prompt, so cut that off
    answer = tokenizer.decode(output[0, prompt_tokens:], skip_special_tokens=True)
    return answer, prompt_tokens, output.shape[1] - prompt_tokens


def get_proof(name, answer):
    # the model often sketches first, so the real proof is in the last code block.
    # we only keep what comes after ":= by"
    blocks = re.findall(r"```lean4?\n(.*?)```", answer, re.DOTALL)
    if not blocks or f"theorem {name}" not in blocks[-1]:
        return None
    theorem = blocks[-1].split(f"theorem {name}", 1)[1]
    if ":= by" not in theorem:
        return None
    return theorem.split(":= by", 1)[1]


if __name__ == "__main__":
    name = "two_ab"
    statement = HEADER + "theorem two_ab (a b : ℝ) : 2 * a * b ≤ a ^ 2 + b ^ 2 := by"

    print("loading the model, takes about a minute and a half")
    tokenizer, model = load_model()

    print("\n--- the model is writing ---\n")
    answer, _, _ = ask_model(tokenizer, model, [first_message(statement)])

    print("\n--- checking with lean ---\n")
    proof = get_proof(name, answer)
    if proof is None:
        print("no proof found in the answer")
    else:
        print(check(name, statement, proof))
