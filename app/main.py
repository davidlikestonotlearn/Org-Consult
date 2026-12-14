"""Phase 1 API: validate a sales upload without starting a workflow."""

from typing import Annotated, Literal

from fastapi import FastAPI, File, HTTPException, UploadFile
from pydantic import BaseModel

from app.validation import MAX_FILE_BYTES, SalesValidationError, validate_sales_csv

app = FastAPI(
    title="AI Consulting Analyst",
    description="Phase 1: validate a supported sales CSV. Agent execution is not implemented yet.",
    version="0.1.0",
)


class ValidationResult(BaseModel):
    valid: Literal[True] = True
    execution_started: Literal[False] = False
    row_count: int


@app.post("/runs", response_model=ValidationResult)
def validate_upload(file: Annotated[UploadFile, File(description="UTF-8 sales CSV")]) -> ValidationResult:
    """Validate only; this phase creates no run ID and starts no agents."""
    try:
        # Read only one byte beyond the cap, enough to identify oversized files.
        # A sync endpoint runs in FastAPI's thread pool rather than blocking asyncio.
        content = file.file.read(MAX_FILE_BYTES + 1)
        rows = validate_sales_csv(content)
    except SalesValidationError as error:
        detail: dict[str, str | int] = {"message": error.message}
        if error.row is not None:
            detail["row"] = error.row
        if error.field is not None:
            detail["field"] = error.field
        raise HTTPException(status_code=error.status_code, detail=detail) from error
    finally:
        file.file.close()
    return ValidationResult(row_count=len(rows))
