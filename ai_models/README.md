# Models A and B

Models A and B each write and fix `solution.py` and `test_solution.py`, from the same prompts. A run compares their files. Each runs as its own server because it needs a GPU, which Vercel does not have. The backend calls it over HTTP.

| | Model A | Model B |
| :--- | :--- | :--- |
| Original model, with our trained LoRA layers | Qwen2.5-Coder 7B Instruct | IBM Granite 4.2 3B |
| First download | about 15 GB | about 7 GB |
| NVIDIA card | about 8 GB | about 4 GB |
| Trained files | `models/model_a/` | `models/model_b/` |
| Server | `ai_models.server:model_a`, port 8110 | `ai_models.server:model_b`, port 8100 |
| Notebook | [`Run_Model_A.ipynb`](Run_Model_A.ipynb) | [`Run_Model_B.ipynb`](Run_Model_B.ipynb) |
| Settings | `MODEL_A_URL`, `MODEL_A_API_KEY` | `MODEL_B_URL`, `MODEL_B_API_KEY` |

| File | Purpose |
| :--- | :--- |
| `prompts.py` | The exact prompts used in training. The backend uses them too |
| `writers.py` | Loads and runs either model |
| `server.py` | The HTTP server of either model |
| `models/` | The trained files. Not in git: they are too large for GitHub |

## Run one

The commands are for Model A. For Model B, use its values from the table.

1. Copy `models/model_a` from the team's Drive to `ai_models/models/model_a`, or set `MODEL_A_DIR` to where it is.
2. Install and start it from the project folder. The first start downloads the original model.

```bash
pip install -r ai_models/requirements.txt
MODEL_A_API_KEY=<a long random key> uvicorn ai_models.server:model_a --port 8110
```

3. In the backend's `.env`, set `MODEL_A_URL` and the same `MODEL_A_API_KEY`, then restart the backend. On the site, an administrator can enter them under **Settings > Connections** instead.

`MODEL_A_ALLOW_CPU=1` runs it without an NVIDIA card, but one file can take longer than the backend waits (280 seconds).

**On Colab:** open the model's notebook, choose a T4 GPU and run the cells in order. It copies the weights from your Drive, starts and tests the server, and opens the same address every time. The key comes from Colab's Secrets, so the site or `.env` is set up only once. Keep the key secret, because anyone with it and the address can use the server.

**Both at the same time:** use one Colab session and one ngrok account for each model, because a free ngrok account has one address. A run also works with only one of them: it then has one file to score on each track.

## Quality

Measured on tasks that were not in the training data:

| Task | Cases | Model A | Model B |
| :--- | :--- | :--- | :--- |
| Write code | 160 | 79.4% | 67.5% |
| Write tests | 160 | 48.1% | 45.6% |
| Fix code | 80 | 88.7% | 90.0% |
| Fix tests | 80 | 78.7% | 81.3% |
| Our Jira stories, code | 12 | 8 of 12 | 7 of 12 |
| Our Jira stories, tests | 12 | 3 of 12 | 2 of 12 |

Always check the output of both models, and run it only in a sandbox. Part of the training data (KodCode) is for non-commercial use only.


# Model C

The trained Phi-4-mini reviewer runs in a separate inference worker. See [Model C setup](MODEL_C.md).
