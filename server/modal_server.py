# the same model on a rented h100, for when the gx10 is too slow to wait for
# deploy it once with: uv run modal deploy server/modal_server.py
# it only costs money while it's answering, plus starting up and a minute of waiting at the end

import subprocess
import time
import urllib.request

import modal

MODEL = "Goedel-LM/Goedel-Prover-V2-8B"
PORT = 8000

app = modal.App("lean-prover")
# the weights stay here between runs, so they only download once
weights = modal.Volume.from_name("prover-weights", create_if_missing=True)
image = (
    modal.Image.debian_slim(python_version="3.12")
    .uv_pip_install("vllm==0.36.0")
    .env({"HF_HOME": "/weights"})
)


@app.server(
    image=image,
    gpu="H100",
    volumes={"/weights": weights},
    port=PORT,
    max_containers=1,  # never more than one gpu
    scaledown_window=60,  # turn off after a minute with nothing to do
    target_concurrency=32,
    startup_timeout=15 * 60,
)
class Server:
    @modal.enter()
    def start(self):
        # same settings as start.sh where they can change the answers
        self.vllm = subprocess.Popen(
            [
                "vllm",
                "serve",
                MODEL,
                "--revision=dfd02e6271a58375dfbf3ece0175277cf6b6a89a",
                "--host=0.0.0.0",
                f"--port={PORT}",
                "--dtype=bfloat16",
                "--max-model-len=40960",
                "--max-num-seqs=32",
                "--generation-config=vllm",
            ]
        )
        # only take requests once the model is loaded
        while True:
            if self.vllm.poll() is not None:
                raise RuntimeError("vllm didn't start")
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=5)
                break
            except OSError:
                time.sleep(2)

    @modal.exit()
    def stop(self):
        self.vllm.terminate()
