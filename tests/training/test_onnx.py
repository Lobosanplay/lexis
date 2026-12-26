"""ONNX export parity tests (issue #58)."""

import shutil
import subprocess
from pathlib import Path

import pytest

from training import REPO_ROOT


def _write_baseline_config(tmp_path: Path, data: Path) -> Path:
    p = tmp_path / "bl.toml"
    p.write_text(
        'task = "sentiment"\n'
        "seed = 13\n"
        'device = "cpu"\n'
        "\n"
        "[data]\n"
        f'path = "{data}"\n'
        "\n"
        "[model]\n"
        'kind = "tfidf-lr"\n'
        'analyzer = "word"\n'
        "ngram_min = 1\n"
        "ngram_max = 2\n"
        "min_df = 1\n"
        "sublinear_tf = true\n"
        "alpha = 1.0\n"
        "max_iter = 1000\n",
        encoding="utf-8",
    )
    return p


def _write_transformer_config(tmp_path: Path, pretrained: Path, data: Path) -> Path:
    p = tmp_path / "tr.toml"
    p.write_text(
        'task = "sentiment"\n'
        "seed = 1\n"
        'device = "cpu"\n'
        "\n"
        "[data]\n"
        f'path = "{data}"\n'
        "\n"
        "[model]\n"
        'kind = "transformer"\n'
        'name = "mdeberta-v3-base"\n'
        f'pretrained = "{pretrained}"\n'
        "max_length = 16\n"
        "epochs = 1\n"
        "batch_size = 8\n"
        "learning_rate = 1e-3\n",
        encoding="utf-8",
    )
    return p


@pytest.fixture
def baseline_config(tmp_path: Path, tiny_data: Path) -> Path:
    return _write_baseline_config(tmp_path, tiny_data)


@pytest.fixture
def transformer_config(tmp_path: Path, tiny_data: Path, tiny_pretrained: Path) -> Path:
    return _write_transformer_config(tmp_path, tiny_pretrained, tiny_data)


@pytest.fixture(scope="session")
def sample_texts() -> list[str]:
    return ["good day", "bad experience", "neutral report"]


def _run_export(args: list[str]) -> int:
    """Run main as subprocess and return exit code."""
    uv = shutil.which("uv")
    assert uv is not None
    result = subprocess.run(  # noqa: S603 - fixed argv: uv + training.onnx_export arguments
        [uv, "run", "--no-sync", "python", "-m", "training.onnx_export", *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    return result.returncode


def test_baseline_onnx_export_creates_files(tmp_path: Path, baseline_config: Path) -> None:
    """Export baseline ONNX and verify files exist."""
    export_dir = tmp_path / "onnx_export"
    export_dir.mkdir()

    result = _run_export(
        ["--export-baseline", "--config", str(baseline_config), "--export-dir", str(export_dir)]
    )
    assert result == 0, "Baseline ONNX export failed"

    expected_files = {"model.onnx", "inputs.json", "outputs.json"}
    actual_files = {p.name for p in export_dir.iterdir() if p.is_file()}
    assert actual_files == expected_files, f"expected {expected_files}, got {actual_files}"


def test_baseline_onnx_parity_on_sample_texts(
    tmp_path: Path, baseline_config: Path, sample_texts: list[str]
) -> None:
    """Export baseline ONNX and check parity on sample texts."""
    export_dir = tmp_path / "onnx_export"
    export_dir.mkdir()

    assert (
        _run_export(
            ["--export-baseline", "--config", str(baseline_config), "--export-dir", str(export_dir)]
        )
        == 0
    )

    onnx_path = export_dir / "model.onnx"
    assert onnx_path.exists()

    result = _run_export(
        ["--check", "--config", str(baseline_config), "--export-dir", str(export_dir)]
    )
    assert result == 0, f"Baseline parity check failed with exit code {result}"


def test_transformer_onnx_export_creates_files(
    tmp_path: Path, transformer_config: Path, tiny_pretrained: Path
) -> None:
    """Export transformer ONNX and verify files exist."""
    export_dir = tmp_path / "onnx_export"
    export_dir.mkdir()

    result = _run_export(
        [
            "--export-transformer",
            "--config",
            str(transformer_config),
            "--export-dir",
            str(export_dir),
        ]
    )
    assert result == 0, "Transformer ONNX export failed"

    expected_files = {"model.onnx", "inputs.json", "outputs.json"}
    actual_files = {p.name for p in export_dir.iterdir() if p.is_file()}
    assert actual_files == expected_files, f"expected {expected_files}, got {actual_files}"


def test_transformer_onnx_parity_check_runs_without_error(
    tmp_path: Path, transformer_config: Path, tiny_pretrained: Path, sample_texts: list[str]
) -> None:
    """Run the transformer parity check after exporting; logits must match within tolerance."""
    export_dir = tmp_path / "onnx_export"
    export_dir.mkdir()

    assert (
        _run_export(
            [
                "--export-transformer",
                "--config",
                str(transformer_config),
                "--export-dir",
                str(export_dir),
            ]
        )
        == 0
    )

    onnx_path = export_dir / "model.onnx"
    assert onnx_path.exists()
    result = _run_export(
        ["--check", "--config", str(transformer_config), "--export-dir", str(export_dir)]
    )
    assert result == 0, f"Transformer parity check failed with exit code {result}"
