# how many tokens per second do we get with 1, 8 and 16 proofs at once?
# start the server first, then: uv run server/speed.py

import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

URL = "http://127.0.0.1:8017/v1/chat/completions"
TOKENS = 200


def ask(i):
    body = {
        "model": "Goedel-LM/Goedel-Prover-V2-8B",
        "messages": [
            {"role": "user", "content": f"Prove that {i} + n is at least n, in Lean 4."}
        ],
        "max_tokens": TOKENS,
        "temperature": 1.0,
        "top_p": 0.95,
        "ignore_eos": True,  # always write the full 200 tokens, so the runs are comparable
    }
    request = urllib.request.Request(
        URL, json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request) as response:
        return json.load(response)["usage"]["completion_tokens"]


ask(0)  # warm up

for n in [1, 8, 16]:
    start = time.time()
    with ThreadPoolExecutor(n) as pool:
        total = sum(pool.map(ask, range(n)))
    seconds = time.time() - start
    print(
        f"{n:2} at once: {total / seconds:6.1f} tokens/s in total, {total / seconds / n:5.1f} per proof"
    )
