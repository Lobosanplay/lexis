"""Seeds and deterministic settings (issue #56, ADR 0028)."""

import os
import random
from typing import cast

import numpy as np
import pytest
import torch
from training.reproducibility import data_generator, resolve_device, seed_everything


def _draws() -> tuple[float, float, float]:
    return random.random(), float(np.random.rand()), float(torch.rand(1))


def test_the_same_seed_gives_the_same_draws_from_every_library() -> None:
    seed_everything(7)
    first = _draws()
    seed_everything(7)

    assert _draws() == first


def test_another_seed_gives_other_draws() -> None:
    seed_everything(7)
    first = _draws()
    seed_everything(8)

    assert all(a != b for a, b in zip(_draws(), first, strict=True))


def test_deterministic_settings_are_applied_and_reported() -> None:
    settings = seed_everything(7)

    assert torch.are_deterministic_algorithms_enabled()
    assert torch.backends.cudnn.benchmark is False
    assert torch.backends.cudnn.deterministic is True
    assert os.environ["CUBLAS_WORKSPACE_CONFIG"] == ":4096:8"
    assert settings == {
        "seed": "7",
        "deterministic_algorithms": "true",
        "cudnn_benchmark": "false",
        "cublas_workspace_config": ":4096:8",
    }


def _order(seed: int) -> list[int]:
    return cast("list[int]", torch.randperm(10, generator=data_generator(seed)).tolist())


def test_the_data_order_has_its_own_seeded_generator() -> None:
    order = _order(3)

    torch.manual_seed(99)  # global state doesn't matter
    assert _order(3) == order
    assert _order(4) != order


def test_cpu_is_always_available() -> None:
    assert resolve_device("cpu") == torch.device("cpu")


def test_auto_uses_cuda_only_when_there_is_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    assert resolve_device("auto") == torch.device("cpu")

    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    assert resolve_device("auto") == torch.device("cuda")


def test_asking_for_cuda_without_one_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)

    with pytest.raises(RuntimeError, match="CUDA is not available"):
        resolve_device("cuda")
