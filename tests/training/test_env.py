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
