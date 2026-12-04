"""Input contracts for the original-card / re-measurement-card reconciliation."""
from pydantic import BaseModel, ConfigDict, Field


class OriginalCard(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False, strict=True)
    id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")


class RemeasureCard(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False, strict=True)
    id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    thickness_mm: float = Field(ge=1, le=45)
    width_mm: float = Field(ge=5, le=300)


class CandidateEdge(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False, strict=True)
    original_id: str = Field(min_length=1, max_length=48)
    remeasure_id: str = Field(min_length=1, max_length=48)


class ReconciliationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=3, max_length=120, pattern=r"^[^/\\]+$")
    cut_distance: float = Field(0.26, ge=0.12, le=0.45)
    originals: list[OriginalCard] = Field(min_length=2, max_length=1000)
    remeasures: list[RemeasureCard] = Field(min_length=2, max_length=1000)
    edges: list[CandidateEdge] = Field(min_length=1, max_length=5000)


class LateEdgesInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    edges: list[CandidateEdge] = Field(min_length=1, max_length=5000)


class ConfirmationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    original_id: str = Field(min_length=1, max_length=48)
    remeasure_id: str = Field(min_length=1, max_length=48)
