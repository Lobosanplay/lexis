"""The run config: one TOML file per run, validated, unknown keys rejected (issue #56, ADR 0028)."""

from pathlib import Path

import pytest
from training.config import ConfigError, TfidfLrConfig, TransformerConfig, load_config

from training import REPO_ROOT

BASELINE = """
task = "sentiment"
seed = 13

[model]
kind = "tfidf-lr"
"""

HUB_REVISION = "e73636d4f797dec63c3081bb6ed5c7b0bb3f2089"


def write_config(directory: Path, body: str) -> Path:
    path = directory / "run.toml"
    path.write_text(body, encoding="utf-8")
    return path


def test_a_minimal_baseline_config_gets_defaults(tmp_path: Path) -> None:
    config, raw = load_config(write_config(tmp_path, BASELINE))

    assert (config.task, config.seed, config.device) == ("sentiment", 13, "auto")
    assert config.data.path == "data/prepared/sentiment"
    assert isinstance(config.model, TfidfLrConfig)
    assert config.model.name == "tfidf-lr"
    assert raw == BASELINE.encode()  # the exact bytes, copied next to the model


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (BASELINE + "learning_rte = 0.1\n", "learning_rte"),  # typo in the model section
        (BASELINE.replace("seed = 13", "seed = 13\nsede = 1"), "sede"),  # ... at the top
        (BASELINE.replace('"tfidf-lr"', '"svm"'), "kind"),
        (BASELINE.replace("seed = 13", "seed = -1"), "seed"),
        (BASELINE.replace('"sentiment"', '"Sentiment"'), "task"),
        (BASELINE + "alpha = 0\n", "alpha"),
        (BASELINE + "ngram_min = 3\nngram_max = 2\n", "ngram_max"),
        (BASELINE.replace("seed = 13\n", ""), "seed"),  # required: no silent default seed
        ('task = "sentiment"\nseed = 1\n', "model"),
        (BASELINE + "[evaluate]\nsplit = 'test'\n", "evaluate"),  # the split is a CLI choice
    ],
)
def test_invalid_configs_are_rejected_naming_the_field(
    tmp_path: Path, body: str, message: str
) -> None:
    with pytest.raises(ConfigError, match=message):
        load_config(write_config(tmp_path, body))


def test_broken_toml_is_a_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not valid TOML"):
        load_config(write_config(tmp_path, "task = \n"))


def test_a_missing_file_is_a_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "nope.toml")


def _transformer(pretrained: str, revision: str | None) -> str:
    pin = f'revision = "{revision}"\n' if revision else ""
    return (
        'task = "sentiment"\nseed = 1\n[model]\nkind = "transformer"\nname = "xlmr-base"\n'
        f'pretrained = "{pretrained}"\n{pin}'
    )


def test_a_hub_model_must_be_pinned_to_a_commit(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="pin a revision"):
        load_config(write_config(tmp_path, _transformer("FacebookAI/xlm-roberta-base", None)))
    with pytest.raises(ConfigError, match="40-character commit"):
        load_config(write_config(tmp_path, _transformer("FacebookAI/xlm-roberta-base", "main")))

    config, _ = load_config(
        write_config(tmp_path, _transformer("FacebookAI/xlm-roberta-base", HUB_REVISION))
    )
    assert isinstance(config.model, TransformerConfig)
    assert config.model.revision == HUB_REVISION


def test_a_local_model_folder_needs_no_revision(tmp_path: Path, tiny_pretrained: Path) -> None:
    config, _ = load_config(write_config(tmp_path, _transformer(str(tiny_pretrained), None)))

    assert isinstance(config.model, TransformerConfig)
    assert config.model.revision is None


def test_every_committed_config_is_valid() -> None:
    paths = sorted((REPO_ROOT / "training" / "configs").glob("*.toml"))

    assert paths, "training/configs/ has no configs"
    for path in paths:
        config, _ = load_config(path)
        # The file name says what it trains: sentiment-tfidf-lr.toml
        assert path.stem == f"{config.task}-{config.model.name}"
