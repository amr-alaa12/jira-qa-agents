"""Loads and runs Models A and B: an original model with our trained LoRA layers."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

MODELS_DIR = Path(__file__).resolve().parent / "models"


@dataclass(frozen=True)
class Writer:
    id: str  # model_a: also its folder, and the start of its environment variables
    base: str  # the original model that was trained further
    gpu_gb: int

    @property
    def name(self) -> str:
        return f"Model {self.id[-1].upper()}"

    def env(self, setting: str) -> str:
        return f"{self.id.upper()}_{setting}"


MODEL_A = Writer("model_a", "Qwen/Qwen2.5-Coder-7B-Instruct", gpu_gb=7)
MODEL_B = Writer("model_b", "ibm-granite/granite-4.2-3b", gpu_gb=4)


@dataclass(frozen=True)
class Answer:
    text: str
    tokens_in: int
    tokens_out: int
    finished: bool  # False: cut off at the token limit


def check_files(writer: Writer, folder: Path) -> None:
    config = folder / "adapter_config.json"
    if not config.is_file() or not (folder / "adapter_model.safetensors").is_file():
        raise FileNotFoundError(
            f"{folder} does not hold {writer.name}. Copy models/{writer.id} from the team's "
            "Drive there."
        )
    base = json.loads(config.read_text(encoding="utf-8"))["base_model_name_or_path"]
    if base != writer.base:
        raise ValueError(f"{folder} holds a model built on {base}, not {writer.name}.")


class TrainedModel:
    def __init__(
        self, writer: Writer, folder: Path | None = None, allow_cpu: bool = False
    ) -> None:
        folder = folder or Path(os.getenv(writer.env("DIR")) or MODELS_DIR / writer.id)
        check_files(writer, folder)
        gpu = (
            torch.cuda.is_available()
            and torch.cuda.get_device_properties(0).total_memory / 1e9 >= writer.gpu_gb
        )
        if not gpu and not allow_cpu:
            raise MemoryError(
                f"{writer.name} needs an NVIDIA card with about {writer.gpu_gb} GB. Use Colab, or "
                f"set {writer.env('ALLOW_CPU')}=1 (very slow, {2 * writer.gpu_gb} GB or more of "
                "free memory)."
            )
        if gpu:  # 4-bit, as in training
            options = {
                "dtype": torch.float16,
                "device_map": {"": 0},
                "quantization_config": BitsAndBytesConfig(
                    load_in_4bit=True,
                    bnb_4bit_quant_type="nf4",
                    bnb_4bit_use_double_quant=True,
                    bnb_4bit_compute_dtype=torch.float16,
                ),
            }
        else:
            options = {"dtype": torch.bfloat16}
        self._tokenizer = AutoTokenizer.from_pretrained(folder)
        base = AutoModelForCausalLM.from_pretrained(
            writer.base, attn_implementation="sdpa", **options
        )
        self._model = PeftModel.from_pretrained(base, folder).eval()

    @torch.no_grad()
    def chat(self, messages: list[dict[str, str]], max_tokens: int) -> Answer:
        tokenizer = self._tokenizer
        text = tokenizer.apply_chat_template(
            messages,
            tokenize=False,
            add_generation_prompt=True,
            enable_thinking=False,
            thinking=False,
        )
        inputs = tokenizer(text, add_special_tokens=False, return_tensors="pt").to(
            self._model.device
        )
        pad = tokenizer.eos_token_id if tokenizer.pad_token_id is None else tokenizer.pad_token_id
        output = self._model.generate(
            input_ids=inputs["input_ids"],
            attention_mask=inputs["attention_mask"],
            max_new_tokens=max_tokens,
            pad_token_id=pad,
            do_sample=False,  # the same story always gives the same answer
            temperature=None,
            top_p=None,
            top_k=None,
        )
        tokens_in = inputs["input_ids"].shape[1]
        new = output[0, tokens_in:]
        return Answer(
            text=tokenizer.decode(new, skip_special_tokens=True),
            tokens_in=tokens_in,
            tokens_out=len(new),
            finished=len(new) < max_tokens,
        )
