"""Inference only: the trained Phi-4-mini Model C LoRA reviewer.

The prompt, digit-logit probability calculation and scoring formula come from
the team's supplied models.py and prompts.py. No fine-tuning is performed.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from threading import Lock

from ai_models.prompts import SYSTEM_REV, VERDICTS, review_prompt
from backend.triage_input import clean_python

BASE_MODEL = "microsoft/Phi-4-mini-instruct"
DEFAULT_DIR = Path(__file__).resolve().parent / "models" / "model_c"


def check_files(folder: Path) -> None:
    required = ("adapter_config.json", "adapter_model.safetensors",
                "tokenizer.json", "tokenizer_config.json", "chat_template.jinja")
    if not all((folder / f).is_file() for f in required):
        raise FileNotFoundError(f"{folder} is missing Model C weights or tokenizer files.")
    config = json.loads((folder / "adapter_config.json").read_text(encoding="utf-8"))
    if config.get("base_model_name_or_path") != BASE_MODEL:
        raise ValueError("This adapter was not trained on Phi-4-mini-instruct.")


def chat(tokenizer, prompt: str) -> str:
    messages = [{"role": "system", "content": SYSTEM_REV},
                {"role": "user", "content": prompt}]
    try:
        return tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True,
            enable_thinking=False, thinking=False,
        )
    except Exception:
        return tokenizer.apply_chat_template(
            [{"role": "user", "content": SYSTEM_REV + "\n\n" + prompt}],
            tokenize=False, add_generation_prompt=True,
        )


class ModelC:
    def __init__(self, folder: Path | None = None, allow_cpu: bool = False,
                 threshold: float = .80):
        folder = Path(folder or os.environ.get("MODEL_C_DIR") or DEFAULT_DIR)
        check_files(folder)
        # Heavy dependencies exist only in the model worker, not the web backend.
        import torch
        from peft import PeftModel
        from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

        gpu = (torch.cuda.is_available() and
               torch.cuda.get_device_properties(0).total_memory / 1e9 >= 4)
        if not gpu and not allow_cpu:
            raise MemoryError("Model C needs an NVIDIA GPU of about 4 GB or more. Use a Colab GPU.")
        options = {"dtype": torch.bfloat16}
        if gpu:
            options = {
                "dtype": torch.float16,
                "device_map": {"": 0},
                "quantization_config": BitsAndBytesConfig(
                    load_in_4bit=True, bnb_4bit_quant_type="nf4",
                    bnb_4bit_use_double_quant=True,
                    bnb_4bit_compute_dtype=torch.float16,
                ),
            }
        self._torch = torch
        self._lock = Lock()
        self.threshold = threshold
        self.tok = AutoTokenizer.from_pretrained(folder, local_files_only=True)
        base = AutoModelForCausalLM.from_pretrained(
            BASE_MODEL, attn_implementation="sdpa", **options
        )
        self.m = PeftModel.from_pretrained(base, folder, is_trainable=False).eval()

    def _probabilities(self, prompt: str) -> list[float]:
        # Match the supplied inference code: softmax of ONLY the three digit logits.
        with self._lock, self._torch.no_grad():
            x = self.tok(chat(self.tok, prompt), add_special_tokens=False,
                         return_tensors="pt").to(self.m.device)
            digits = [self.tok(str(i), add_special_tokens=False)["input_ids"][-1]
                      for i in (0, 1, 2)]
            return self.m(
                input_ids=x["input_ids"], attention_mask=x["attention_mask"],
                logits_to_keep=1,
            ).logits[0, -1, digits].float().softmax(-1).tolist()

    def review(self, track: str, requirement: str, artifact: str) -> dict:
        if track not in ("CODE", "TEST"):
            raise ValueError('track must be "CODE" or "TEST"')
        # Compile checks syntax only. Never execute an untrusted candidate here.
        try:
            compile(artifact, "candidate", "exec")
        except (SyntaxError, ValueError) as exc:
            return dict(score=0., verdict="not met", passed=False,
                        probabilities=[1., 0., 0.], note=f"This is not valid Python: {exc}")
        p = self._probabilities(review_prompt(requirement, track, clean_python(artifact)))
        s = round(p[2] + .5 * p[1], 3)
        return dict(score=s, verdict=VERDICTS[p.index(max(p))], passed=s >= self.threshold,
                    probabilities=[round(v, 3) for v in p], note="")

    def pick(self, track: str, requirement: str, candidates: dict[str, str]) -> dict:
        reviews = {k: self.review(track, requirement, v) for k, v in candidates.items()}
        return dict(winner=min(reviews, key=lambda k: (-reviews[k]["score"], len(candidates[k]))),
                    reviews=reviews)
