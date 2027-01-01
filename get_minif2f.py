import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen

from prover import HEADER, run_lean

# pinned to exact commits so the benchmark can't change under us
DEEPSEEK = "https://raw.githubusercontent.com/deepseek-ai/DeepSeek-Prover-V1.5/2c4ba9119eef74d0d611f494261b2c5bae98c69a/datasets/minif2f.jsonl"
GOEDEL = "https://raw.githubusercontent.com/Goedel-LM/Goedel-Prover-V2/2e9036e118464aa96a8bebaf9f5b9d091aa3585c/dataset/minif2f.jsonl"

OUT = Path(__file__).parent / "data" / "minif2f.jsonl"


def download(url, split):
    lines = urlopen(url).read().decode().splitlines()
    problems = []
    for line in lines:
        row = json.loads(line)
        if row["split"] != split:
            continue
        # keep the theorem line up to ":= by", and the english version as a comment above it
        theorem = "theorem " + row["formal_statement"].split("theorem ", 1)[1].strip()
        statement = row["informal_prefix"].strip() + "\n" + theorem
        problems.append({"name": row["name"], "split": split, "statement": statement})
    return problems


def count_loaded(problems):
    # give lean a batch of theorems with sorry as the proof, to see that every statement makes sense
    code = HEADER + "\n\n".join(p["statement"] + "\n  sorry" for p in problems)
    out = run_lean(["--stdin", "--json"], code, timeout=300)
    messages = [
        json.loads(line) for line in out.stdout.splitlines() if line.startswith("{")
    ]
    for m in messages:
        if m["severity"] == "error":
            print("error:", m["data"])
    return sum("declaration uses 'sorry'" in m["data"] for m in messages)


if __name__ == "__main__":
    # validation is for trying things out, test is for the final score only
    problems = download(DEEPSEEK, "valid") + download(GOEDEL, "test")
    good = True
    for split in ["valid", "test"]:
        part = [p for p in problems if p["split"] == split]
        batches = [part[i : i + 62] for i in range(0, len(part), 62)]
        with ThreadPoolExecutor(4) as pool:
            loaded = sum(pool.map(count_loaded, batches))
        print(f"{split}: {len(part)} problems, {loaded} load in lean")
        good = good and len(part) == loaded == 244

    # only replace the old file if everything is fine
    if not good:
        sys.exit("something is wrong with the download, so nothing was saved")
    OUT.parent.mkdir(exist_ok=True)
    with open(OUT, "w") as f:
        f.writelines(json.dumps(p, ensure_ascii=False) + "\n" for p in problems)
