"""Shared contract; no model substitution or network fallback."""
from typing import Literal, Protocol
from pydantic import BaseModel, Field

class Evidence(BaseModel):
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    quote: str

class AdditionalIssue(BaseModel):
    """Another distinct problem in the same feedback, routed to its own department queue."""
    issue_type_id: str
    issue_name: str | None = None
    severity: Literal['low', 'medium', 'high', 'critical']
    owner_department: str | None = None
    actionable: bool
    evidence: Evidence

class Prediction(BaseModel):
    issue_type_id: str
    severity: Literal['low', 'medium', 'high', 'critical']
    actionable: bool
    confidence: float = Field(ge=0, le=1)
    model_version: str = Field(min_length=1)
    evidence: list[Evidence] = Field(min_length=1)
    provider: Literal['local', 'nvidia', 'openrouter'] = 'local'
    execution_mode: Literal['offline', 'online'] = 'offline'
    detected_language: str | None = Field(default=None, max_length=100)
    normalized_english: str | None = Field(default=None, max_length=20000)
    issue_name: str | None = None
    policy_floor: Literal['low', 'medium', 'high', 'critical'] | None = None
    owner_department: str | None = None
    routing: str | None = Field(default=None, max_length=40)
    recommended_action: str | None = Field(default=None, max_length=1000)
    additional_issues: list[AdditionalIssue] | None = Field(default=None, max_length=5)

    def validate_against(self, original: str, taxonomy: set[str]):
        if self.issue_type_id not in taxonomy:
            raise ValueError('Issue ID absent from official taxonomy')
        for extra in self.additional_issues or ():
            if extra.issue_type_id not in taxonomy:
                raise ValueError('Additional issue ID absent from official taxonomy')
        for span in [*self.evidence, *(extra.evidence for extra in self.additional_issues or ())]:
            if span.end <= span.start or span.end > len(original) or original[span.start:span.end] != span.quote:
                raise ValueError('Evidence must exactly match original text offsets')
        return self

class IntelligenceEngine(Protocol):
    def analyze(self, text: str) -> Prediction: ...

class ModelUnavailable(RuntimeError):
    pass

class UnavailableEngine:
    def analyze(self, text: str) -> Prediction:
        raise ModelUnavailable('Verified local checkpoint and official taxonomy required')
