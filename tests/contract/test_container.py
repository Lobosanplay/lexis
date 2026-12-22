"""Rules for the production image and its compose service (issue #27, ADR 0017).

These read the files; the image's actual behaviour (non-root, no dev tools, healthy) is checked
by scripts/smoke-image.sh in CI.
"""

import re
import tomllib
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
# Joined like the build tool reads it: a trailing backslash continues the instruction.
CONTAINERFILE = re.sub(r"\\\n\s*", " ", (ROOT / "Containerfile").read_text(encoding="utf-8"))
FROM_LINES = re.findall(r"^FROM\s+(\S+)", CONTAINERFILE, re.MULTILINE)
FINAL_STAGE = CONTAINERFILE.rsplit("\nFROM ", 1)[1]


def _api_service() -> dict[str, Any]:  # YAML is untyped
    compose: dict[str, Any] = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    service: dict[str, Any] = compose["services"]["api"]
    return service


def test_every_base_image_is_pinned_by_version_and_digest() -> None:
    assert len(FROM_LINES) >= 3  # uv, builder, runtime
    for image in FROM_LINES:
        name, _, digest = image.partition("@")
        assert re.fullmatch(r"sha256:[0-9a-f]{64}", digest), f"{image}: pin a digest"
        tag = name.rsplit(":", 1)[-1]
        assert re.match(r"\d+\.\d+", tag), f"{image}: use an explicit version tag, not {tag!r}"


def test_builder_and_runtime_use_the_same_python_image() -> None:
    # The venv's interpreter path must exist in the runtime stage.
    python_images = [image for image in FROM_LINES if "/python:" in image]
    assert len(python_images) == 2
    assert len(set(python_images)) == 1


def test_runtime_runs_as_a_numeric_non_root_user() -> None:
    [user] = re.findall(r"^USER\s+(\S+)", FINAL_STAGE, re.MULTILINE)
    uid = user.split(":")[0]
    # Numeric, so orchestrators can verify "runAsNonRoot" without reading /etc/passwd.
    assert uid.isdigit()
    assert int(uid) != 0


def test_runtime_has_no_build_tools() -> None:
    assert "uv" not in re.findall(r"^COPY --from=(\S+)", FINAL_STAGE, re.MULTILINE)
    assert not re.search(r"apt-get install|pip install|uv sync", FINAL_STAGE)


def test_healthcheck_and_command_use_exec_form() -> None:
    # Exec form: the process gets signals directly (clean shutdown on SIGTERM).
    assert re.search(
        r'^HEALTHCHECK .*CMD \["python", "-m", "lexis.healthcheck"\]', FINAL_STAGE, re.M
    )
    assert re.search(r'^CMD \["uvicorn", "--factory", "lexis.main:create_app"', FINAL_STAGE, re.M)


def test_ignore_file_keeps_secrets_and_bulk_out_of_the_build_context() -> None:
    patterns = set((ROOT / ".dockerignore").read_text(encoding="utf-8").split())
    assert {".env", ".env.*", ".git", ".venv", "tests", "docs"} <= patterns
    assert "!.env.example" not in patterns  # nothing env-like is needed in the image
    # Podman prefers .containerignore and would silently ignore .dockerignore.
    assert not (ROOT / ".containerignore").exists()


def test_compose_api_service_is_opt_in_hardened_and_healthy() -> None:
    api = _api_service()

    assert api["profiles"] == ["app"]
    assert api["build"] == {"context": ".", "dockerfile": "Containerfile"}
    assert all(port.startswith("127.0.0.1:") for port in api["ports"])
    assert api["healthcheck"]["test"] == ["CMD", "python", "-m", "lexis.healthcheck"]
    assert {name: dep["condition"] for name, dep in api["depends_on"].items()} == {
        "postgres": "service_healthy",
        "redis": "service_healthy",
    }
    assert api["read_only"] is True
    assert api["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in api["security_opt"]
    # Inside the compose network the services are reached by name, not 127.0.0.1.
    env = api["environment"]
    assert (env["LEXIS_POSTGRES_HOST"], env["LEXIS_REDIS_HOST"]) == ("postgres", "redis")


def test_compose_mlflow_is_opt_in_pinned_and_never_needed_by_the_api() -> None:
    # ADR 0027: training-only, so its own profile; the API must start without it.
    compose: dict[str, Any] = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    mlflow: dict[str, Any] = compose["services"]["mlflow"]

    assert mlflow["profiles"] == ["mlops"]
    assert all(
        "mlflow" not in service.get("depends_on", {}) for service in compose["services"].values()
    )

    image, _, digest = mlflow["image"].partition("@")
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", digest), "pin a digest"
    # Client and server on the same version: the REST API isn't promised across versions.
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    client = next(d for d in pyproject["dependency-groups"]["training"] if d.startswith("mlflow"))
    assert image.endswith(":v" + client.split("==")[1])

    assert mlflow["ports"] == ["127.0.0.1:5000:5000"]
    assert "--serve-artifacts" in mlflow["command"]
    assert mlflow["volumes"] == ["mlflowdata:/mlflow"]
    assert "mlflowdata" in compose["volumes"]
    assert mlflow["environment"]["MLFLOW_SERVER_ENABLE_JOB_EXECUTION"] == "false"
    assert mlflow["read_only"] is True
    assert mlflow["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in mlflow["security_opt"]
    assert "/health" in " ".join(mlflow["healthcheck"]["test"])
