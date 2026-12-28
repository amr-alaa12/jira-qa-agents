# Model C — Reviewer (inference only)

Model C is the team's trained Phi-4-mini-instruct LoRA adapter. The base
model is downloaded once by the GPU worker; the supplied adapter and tokenizer
are loaded unchanged. The API receives the original story and acceptance
criteria and one generated Python candidate (CODE or TEST). It does not execute
candidate code. It checks syntax, applies the original training prompt, computes
the three digit probabilities and returns the original rounded score:
`P(2) + 0.5 * P(1)`. The Designer still selects the best candidate and applies
the configurable review threshold (default 0.80). The model returns a verdict,
not a natural language diagnosis; feedback is generic unless syntax is invalid.

## Run on Google Colab (recommended)

1. Keep your original `model_c` folder in shared Drive; add a shortcut in My Drive
   or adjust the path in the notebook. It must directly contain the adapter
   config, safetensors, tokenizer, tokenizer config and chat template.
2. Open `ai_models/Run_Model_C.ipynb` in Colab, select a **T4 GPU** (or another
   NVIDIA GPU). Use a separate runtime from Models B and D.
3. Add Colab Secrets `MODEL_C_API_KEY` and `NGROK_AUTHTOKEN` (grant notebook
   access). Generate a unique key with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
   Never commit these keys. Use your team's own ngrok account; the tunnel
   receives candidate code and requirements so use approved data only.
4. Run all cells; upload the updated project ZIP when prompted. The notebook
   tests local and tunnel inference, then prints the HTTPS Model C URL.
5. Set these values in the backend's `.env` or the Vercel environment settings:

   ```dotenv
   MODEL_C_URL=https://YOUR-TUNNEL.ngrok-free.app
   MODEL_C_API_KEY=YOUR_MODEL_C_API_KEY
   ```

   Restart the backend or redeploy. Keep Colab running; update the URL when
   the tunnel changes. Settings > Connections will list Reviewer as connected
   when configured. That indication is a configuration check, not a live
   health check. Verify using the notebook's smoke test.

## Alternative: run locally (GPU machine)

From the repository root (use a separate Python environment):
```bash
python -m pip install -r ai_models/requirements-model-c.txt
```
Copy the actual trained directory to `ai_models/models/model_c` or set
`MODEL_C_DIR` to its absolute path. For PowerShell:
```powershell
$env:MODEL_C_DIR = "C:\path\to\model_c"
$env:MODEL_C_API_KEY = "YOUR_RANDOM_32_OR_MORE_CHARACTER_KEY"
python -m uvicorn ai_models.model_c_server:app --host 127.0.0.1 --port 8120
```
Set `MODEL_C_URL=http://localhost:8120` and the same key in the backend's
environment. A CPU fallback (`MODEL_C_ALLOW_CPU=1`) requires substantial free
RAM and can be slow. Colab is recommended for a laptop with 8 GB RAM.

## Verify

```bash
python -m pytest tests/test_model_c.py -q
```
These tests cover scoring, API authentication, request formatting, response
validation, and pipeline registration without loading the checkpoint. To run
the optional real checkpoint test set `MODEL_C_TEST_PATH` to the exact adapter
folder in a GPU environment with worker dependencies installed. No training.

The original evaluation found four of eight healthy Jira candidates scored
higher than their faulty counterparts. Keep sandbox verification and human approval.
A review score is not a guarantee of correctness.

Model A is not yet connected in the provided repository snapshot: Model C can
review whichever candidate(s) the Designer actually generates. Model B, Model D,
MongoDB, Jira and a working sandbox still need their normal configuration.
