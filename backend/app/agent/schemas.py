"""What the model may return at the end of an agent turn.

The JSON schema sent to the model is derived from these models (strict structured output); the same
models validate the reply. Limits that the strict schema cannot express (lengths, counts) are
enforced here and fed back to the model once as a correction if violated.
"""
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.tools.registry import strict_schema

Label = Literal["bug", "new_feature", "enhancement", "configuration", "duplicate", "undetermined"]
NextAction = Literal["ask_user", "continue_investigation", "await_approval", "draft_prd", "escalate", "resolve",
                     "close_duplicate"]


class Fact(BaseModel):
    statement: str = Field(max_length=500)
    source: str = Field(description="'user' if the requester said it, or an evidence id such as 'E3'")


class NewQuestion(BaseModel):
    question: str = Field(max_length=400)
    why_it_matters: str = Field(max_length=300)


class Assumption(BaseModel):
    statement: str = Field(max_length=400)
    status: Literal["unverified", "challenged", "confirmed", "rejected"]


class ClassificationOut(BaseModel):
    label: Label
    rationale: str = Field(max_length=1200, description="Why, citing evidence ids where they exist")
    evidence_ids: list[str] = Field(description="Evidence ids (E1, E2, ...) that support this label")
    self_reported_confidence: Literal["low", "medium", "high"] = Field(
        description="Your own estimate. It is shown to users as uncalibrated.")
    change_reason: str | None = Field(None, max_length=600,
                                      description="Required when this changes an earlier classification")
    duplicate_of_issue_key: str | None = Field(None, description="e.g. NW-12, only when label is duplicate")


class RootCause(BaseModel):
    hypothesis: str = Field(max_length=1200)
    evidence_ids: list[str]
    status: Literal["suspected", "confirmed", "ruled_out"]


class AgentOutcome(BaseModel):
    message_to_user: str = Field(max_length=4000, description="What the requester reads. Conversational, concise.")
    understanding: str = Field(max_length=1500, description="Your current one-paragraph understanding of the problem")
    new_facts: list[Fact]
    answered_question_ids: list[str] = Field(description="Ids of open questions the latest messages answered")
    dropped_question_ids: list[str] = Field(description="Ids of open questions that no longer matter")
    new_questions: list[NewQuestion] = Field(description="At most 3, only what tools cannot answer")
    assumptions: list[Assumption]
    classification: ClassificationOut | None
    root_cause: RootCause | None
    next_action: NextAction
    decision_summary: str = Field(max_length=800, description="A short rationale for reviewers: what you concluded "
                                                              "and why, citing evidence ids. Not a reasoning log.")

    @field_validator("new_questions")
    @classmethod
    def _few_questions(cls, v):
        if len(v) > 3:
            raise ValueError("ask at most 3 new questions per turn")
        return v


OUTCOME_SCHEMA = strict_schema(AgentOutcome.model_json_schema())
