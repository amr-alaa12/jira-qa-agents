# Model D local setup

The backend can run the team's four-class ModernBERT classifier locally. The API works without the optional dependencies, but verification requires all pipeline parts. The reviewer (Model C) is still unconfigured in this checkout.

1. Use Python 3.12 and the same environment as your backend. From the repository root, install the usual backend dependencies, then the optional model dependencies. For a CPU-only machine install CPU PyTorch first.

   ~~~powershell
   python -m pip install -r requirements.txt
   python -m pip install torch==2.16.0 --index-url https://download.pytorch.org/whl/cpu
   python -m pip install -r ai_models/requirements-model-d.txt
   ~~~

2. Copy the team's shared Drive model_d folder to ai_models/models/model_d. The directory must directly contain config.json, model.safetensors, tokenizer.json and tokenizer_config.json. Keep the checkpoint local. Git ignores ai_models/models/. The backend uses the formatter in backend/triage_input.py and never executes Python scripts from the weights directory.

3. Add this line to the backend's local .env and restart the API worker.

   ~~~
   MODEL_D_PATH=ai_models/models/model_d
   ~~~

4. Verify real inference from the repository root.

   ~~~powershell
   $env:MODEL_D_TEST_PATH="ai_models/models/model_d"
   python -m pytest tests/test_model_d.py -q
   ~~~

   Expect nine passes. Without MODEL_D_TEST_PATH the real checkpoint test is skipped. The connections screen checks for local files and dependencies. Weights load on first inference, so the real checkpoint test is the readiness check.

## Behavior

The adapter follows the supplied use_model.py inference limit of 1,024 tokens. Training used 1,536. Inference stays offline on CPU. The training formatter takes the failing log, selected tests and code, requirement and repeated outcomes. When multiple failures occur the adapter focuses the log on the requested failure.

CODE_BUG targets code, TEST_CASE_ISSUE targets tests and ENVIRONMENT retries unchanged. FLAKY has no predicted culprit, so the Designer escalates. Below 0.80 confidence the supplied model requests human review. Below 0.50 the technical document also marks the classification provisional. Confidence is not a guarantee of correctness. In a manual check changing the shipping boundary so that the test was wrong still produced CODE_BUG. Review code versus test disagreements before accepting repairs.

GitHub contains the integration and tests. Each worker needs the weights and optional dependencies installed separately.
