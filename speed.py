# how many tokens per second do we get with 1, 16 and 32 proofs at once?
# uv run speed.py gx10, or uv run speed.py modal (costs about 15 cents)

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from model import MODEL, connect, send, wake_up

server = connect(sys.argv[1])


def ask(i):
    body = {
        "model": MODEL,
        "messages": [
            {"role": "user", "content": f"Prove that {i} + n is at least n, in Lean 4."}
        ],
        "max_tokens": 200,
        "temperature": 1.0,
        "top_p": 0.95,
        "ignore_eos": True,  # always write the full 200 tokens, so the runs are comparable
    }
    with send(server, "/v1/chat/completions", body) as response:
        return json.load(response)["usage"]["completion_tokens"]


wake_up(server)
ask(0)  # warm up

for n in [1, 16, 32]:
    start = time.time()
    with ThreadPoolExecutor(n) as pool:
        total = sum(pool.map(ask, range(n)))
    speed = total / (time.time() - start)
    print(f"{n:2} at once: {speed:6.1f} tokens/s in total, {speed / n:5.1f} per proof")
