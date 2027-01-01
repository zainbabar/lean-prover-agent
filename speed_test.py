import time

from model import PROMPT, load_model
from prover import HEADER

# compares tokens per second with the speed-up code (kernels) off and on
if __name__ == "__main__":
    tokenizer, model = load_model()
    statement = (
        HEADER + "theorem two_ab (a b : ℝ) : 2 * a * b ≤ a ^ 2 + b ^ 2 := by\n  sorry"
    )
    messages = [{"role": "user", "content": PROMPT.format(statement)}]
    text = tokenizer.apply_chat_template(
        messages, tokenize=False, add_generation_prompt=True
    )
    inputs = tokenizer(text, return_tensors="pt").to("cuda")

    # alternate so other jobs on the gpu affect both about equally
    for kernels in [False, True, False, True, False, True]:
        model.set_use_kernels(kernels)
        # short warm up so compile time isn't counted
        model.generate(**inputs, max_new_tokens=5, do_sample=False)
        start = time.time()
        model.generate(
            **inputs, max_new_tokens=100, min_new_tokens=100, do_sample=False
        )
        print(f"kernels {kernels}: {100 / (time.time() - start):.2f} tokens/s")
