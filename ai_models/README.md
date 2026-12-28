# Model B

Model B writes and fixes `solution.py` and `test_solution.py`. It is IBM Granite 4.2 3B with our trained LoRA layers. It runs as its own server because it needs a GPU, which Vercel does not have. The backend calls it over HTTP.

| File | Purpose |
| :--- | :--- |
| `prompts.py` | The exact prompts used in training. The backend uses them too |
| `model_b.py` | Loads and runs the model |
| `server.py` | The HTTP server |
| `Run_Model_B.ipynb` | Runs the server on Colab |
| `models/model_b/` | The trained files. Not in git: they are too large for GitHub |

## Run it

1. Copy `models/model_b` from the team's Drive to `ai_models/models/model_b`, or set `MODEL_B_DIR` to where it is.
2. Install and start it from the project folder. The first start downloads the original model (about 7 GB).

```bash
pip install -r ai_models/requirements.txt
MODEL_B_API_KEY=<a long random key> uvicorn ai_models.server:app --port 8100
```

3. In the backend's `.env`, set `MODEL_B_URL` and the same `MODEL_B_API_KEY`, then restart the backend.

It needs an NVIDIA card with about 4 GB. `MODEL_B_ALLOW_CPU=1` runs it without one, but one file can take longer than the backend waits (280 seconds).

**On Colab:** upload [`Run_Model_B.ipynb`](Run_Model_B.ipynb), choose a T4 GPU and run the cells in order. It copies the weights from your Drive, starts and tests the server, and opens the same `MODEL_B_URL` every time. The key comes from Colab's Secrets, so the site or `.env` is set up only once. Keep the key secret, because anyone with it and the address can use the server.

## Quality

Measured on tasks that were not in the training data:

| Task | Cases | Success |
| :--- | :--- | :--- |
| Write code | 160 | 67.5% |
| Write tests | 160 | 45.6% |
| Fix code | 80 | 90.0% |
| Fix tests | 80 | 81.3% |
| Our Jira stories, code | 12 | 7 of 12 |
| Our Jira stories, tests | 12 | 2 of 12 |

Always check its output, and run it only in a sandbox. Part of the training data (KodCode) is for non-commercial use only.


# Model C

The trained Phi-4-mini reviewer runs in a separate inference worker. See [Model C setup](MODEL_C.md).
