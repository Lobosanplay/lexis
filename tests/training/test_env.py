"""`python -m training.env`: what the training environment can do (issue #53, ADR 0025).

Runs only with the training group installed (CPU torch in CI, CUDA torch locally).
"""

import pytest
import torch

from training import env


def test_the_report_names_every_library_and_the_device() -> None:
    report = env.describe()

    assert set(report) >= {
        "python",
        "torch",
        "transformers",
        "datasets",
        "scikit-learn",
        "accelerate",
        "onnx",
        "cuda",
        "device",
    }
    assert report["torch"] == torch.__version__


def test_without_cuda_the_device_is_the_cpu(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)

    report = env.describe()

    assert (report["cuda"], report["device"]) == ("not available", "cpu")


def test_require_gpu_fails_without_cuda(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)

    assert env.main(["--require-gpu"]) == 1
    assert "CUDA is not available" in capsys.readouterr().err


def test_the_report_is_printed_one_line_per_item(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)

    assert env.main([]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert f"torch: {torch.__version__}" in lines
    assert "device: cpu" in lines


@pytest.mark.skipif(not torch.cuda.is_available(), reason="needs a CUDA GPU (local only)")
def test_the_gpu_is_described_when_present() -> None:
    report = env.describe()

    # e.g. "cuda:0 NVIDIA GeForce RTX 3050 6GB Laptop GPU, 5.2 of 5.7 GB free"
    assert report["device"].startswith("cuda:0 ")
    assert report["device"].endswith(" GB free")
    assert report["cuda"] == torch.version.cuda


def test_a_gpu_is_described_by_name_and_free_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    # The GPU branch, faked: CI has no GPU, and this code must not first fail on a laptop.
    def device_name(device: int) -> str:
        return "Fake GPU"

    def mem_get_info(device: int) -> tuple[int, int]:
        return 3 * 2**30, 6 * 2**30  # (free, total) bytes

    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(torch.cuda, "get_device_name", device_name)
    monkeypatch.setattr(torch.cuda, "mem_get_info", mem_get_info)
    monkeypatch.setattr(torch.version, "cuda", "13.2")

    report = env.describe()

    assert (report["cuda"], report["device"]) == ("13.2", "cuda:0 Fake GPU, 3.0 of 6.0 GB free")
