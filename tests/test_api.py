from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.validation import MAX_FILE_BYTES

SAMPLE = Path(__file__).resolve().parents[1] / "sample_data" / "sales.csv"


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_upload_returns_validation_only(client):
    response = client.post("/runs", files={"file": ("sales.csv", SAMPLE.read_bytes(), "text/csv")})
    assert response.status_code == 200
    assert response.json() == {"valid": True, "execution_started": False, "row_count": 10}


def test_docs_and_openapi_describe_the_upload_contract(client):
    assert client.get("/docs").status_code == 200
    schema = client.get("/openapi.json").json()
    assert set(schema["paths"]) == {"/runs"}
    operation = schema["paths"]["/runs"]["post"]
    assert "multipart/form-data" in operation["requestBody"]["content"]
    assert "200" in operation["responses"]
    result_schema = schema["components"]["schemas"]["ValidationResult"]
    assert "run_id" not in result_schema["properties"]
    assert "execution_started" in result_schema["properties"]


def test_missing_upload_is_rejected(client):
    assert client.post("/runs").status_code == 422


def test_invalid_upload_error_identifies_row_and_field(client):
    content = b"date,product,region,revenue,units_sold\n2026-02-30,Laptop,West,1,1\n"
    response = client.post("/runs", files={"file": ("sales.csv", content)})
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["field"] == "date"
    assert detail["row"] == 2
    assert "YYYY-MM-DD" in detail["message"]


def test_oversized_upload_returns_413(client):
    response = client.post("/runs", files={"file": ("sales.csv", b"x" * (MAX_FILE_BYTES + 1))})
    assert response.status_code == 413
    assert "5 MiB" in response.json()["detail"]["message"]


def test_filename_and_content_type_do_not_control_storage(client, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    response = client.post(
        "/runs",
        files={"file": ("../../unexpected.csv", SAMPLE.read_bytes(), "application/octet-stream")},
    )
    assert response.status_code == 200
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("path", ["/runs/unknown", "/runs/unknown/logs", "/runs/unknown/download"])
def test_later_phase_endpoints_are_not_implemented(client, path):
    assert client.get(path).status_code == 404
