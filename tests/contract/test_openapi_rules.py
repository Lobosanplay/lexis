"""Rules every operation in the public schema must follow (issue #26, ADR 0016).

They run on the generated schema, so endpoints added later (M4-M6) are checked automatically.
"""

from typing import Any

import pytest
from jsonschema import Draft202012Validator
from jsonschema.protocols import Validator

from lexis.api.contract import contract_schema
from lexis.api.errors import PROBLEM_JSON

# Documented error responses that intentionally aren't Problem Details (ADR 0013).
NON_PROBLEM_ERRORS = {("/ready", "get", "503")}

Schema = dict[str, Any]  # OpenAPI documents are untyped JSON


@pytest.fixture(scope="module")
def schema() -> Schema:
    return contract_schema()


def _operations(schema: Schema) -> list[tuple[str, str, Schema]]:
    return [
        (path, method, operation)
        for path, methods in schema["paths"].items()
        for method, operation in methods.items()
    ]


def test_info_has_description_license_and_repository_link(schema: Schema) -> None:
    assert len(schema["info"]["description"]) > 200
    assert schema["info"]["license"]["identifier"] == "MIT"
    assert schema["externalDocs"]["url"].startswith("https://github.com/")


def test_every_operation_is_documented(schema: Schema) -> None:
    for path, method, operation in _operations(schema):
        where = f"{method.upper()} {path}"
        assert operation.get("tags"), f"{where}: add tags"
        assert operation.get("summary"), f"{where}: add a summary"
        assert operation.get("description"), f"{where}: add a docstring (becomes the description)"
        for code, response in operation["responses"].items():
            assert response["description"] != "Successful Response", f"{where} {code}: name it"


def test_operation_ids_are_the_function_names_and_unique(schema: Schema) -> None:
    ids = [operation["operationId"] for _, _, operation in _operations(schema)]

    assert len(ids) == len(set(ids)), f"duplicate operationId: {ids}"
    assert {"health", "ready"} <= set(ids)


def test_every_tag_used_is_declared_with_a_description(schema: Schema) -> None:
    declared = {tag["name"]: tag.get("description") for tag in schema.get("tags", [])}
    used = {tag for _, _, operation in _operations(schema) for tag in operation["tags"]}

    assert used <= set(declared), f"declare these in openapi_tags: {used - set(declared)}"
    assert all(declared[tag] for tag in used)


def test_error_responses_are_problem_details(schema: Schema) -> None:
    for path, method, operation in _operations(schema):
        for code, response in operation["responses"].items():
            if int(code) < 400 or (path, method, code) in NON_PROBLEM_ERRORS:
                continue
            content = response["content"]
            assert list(content) == [PROBLEM_JSON], f"{method.upper()} {path} {code}"
            assert content[PROBLEM_JSON]["schema"]["$ref"].endswith("/ProblemDetails")


def _validator(response_schema: Schema, components: Schema) -> Validator:
    # Validate against the *contract* (what generated clients see), not the Python models.
    # Embedding `components` lets "#/components/..." refs resolve. Returning the `Validator`
    # protocol gives pyright the clean signature (the class has an untyped legacy overload).
    return Draft202012Validator({**response_schema, "components": components})


def test_every_response_has_examples_that_match_its_schema(schema: Schema) -> None:
    for path, method, operation in _operations(schema):
        for code, response in operation["responses"].items():
            where = f"{method.upper()} {path} {code}"
            for media_type, content in response["content"].items():
                examples: dict[str, Any] = content.get("examples", {})
                assert examples, f"{where} {media_type}: add examples"
                validator = _validator(content["schema"], schema["components"])
                for example_name, example in examples.items():
                    assert example.get("summary"), f"{where} {example_name}: add a summary"
                    errors = [e.message for e in validator.iter_errors(example["value"])]
                    assert errors == [], f"{where} example {example_name!r}: {errors}"
