"""Tool specifications: schema, risk class, timeout and handler for every agent tool.

A tool that is not registered here cannot be executed: the policy gate rejects unknown names.
"""
import copy
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Issue

Risk = Literal["read", "sandbox", "state_change", "external_write"]


@dataclass
class ToolContext:
    db: Session
    settings: Settings
    org_id: uuid.UUID
    org_settings: dict
    issue: Issue
    run_id: uuid.UUID | None
    actor_type: Literal["agent", "user"]
    actor_id: uuid.UUID | None          # human who triggered the run, or who approved the action
    actor_role: str | None
    executed_calls: set[str] = field(default_factory=set)  # canonical "name:args" executed in this run


@dataclass
class ToolResult:
    output: Any
    summary: str                         # one line, becomes the evidence summary
    evidence_kind: str = "tool_result"
    knowledge_id: uuid.UUID | None = None


class ToolError(Exception):
    """Expected failure the model should see and adapt to (bad path, rejected patch, missing config)."""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]
    risk: Risk
    handler: Callable[[ToolContext, Any], ToolResult]
    timeout_s: float = 20.0
    produces_evidence: bool = True

    def tool_schema(self) -> dict:
        """Provider-neutral tool definition; each model adapter translates it (llm.py, groq_llm.py)."""
        return {"name": self.name, "description": self.description, "strict": True,
                "input_schema": strict_schema(self.input_model.model_json_schema())}


REGISTRY: dict[str, ToolSpec] = {}


def register(spec: ToolSpec) -> ToolSpec:
    if spec.name in REGISTRY:
        raise ValueError(f"duplicate tool {spec.name}")
    REGISTRY[spec.name] = spec
    return spec


_UNSUPPORTED = {"title", "default", "minLength", "maxLength", "minimum", "maximum", "exclusiveMinimum",
                "exclusiveMaximum", "pattern", "minItems", "maxItems", "format", "examples"}


def strict_schema(schema: dict) -> dict:
    """Make a pydantic JSON schema acceptable for strict tool use / structured outputs.

    Every object gets additionalProperties=false and all properties required (optional fields are
    already nullable in the pydantic schema). Constraint keywords are stripped from what the model
    sees; the same constraints are still enforced by pydantic when we validate the input.
    """
    schema = copy.deepcopy(schema)
    defs = schema.pop("$defs", {})

    def walk(node):
        if isinstance(node, dict):
            if "$ref" in node:
                ref = node.pop("$ref").split("/")[-1]
                node.update(walk(copy.deepcopy(defs[ref])))
            for key in list(node):
                if key in _UNSUPPORTED:
                    node.pop(key)
            if node.get("type") == "object" or "properties" in node:
                node["type"] = "object"
                node.setdefault("properties", {})
                node["additionalProperties"] = False
                node["required"] = list(node["properties"].keys())
                for prop in node["properties"].values():  # keys here are field names, not keywords
                    walk(prop)
            for key, v in node.items():
                if key != "properties":
                    walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
        return node

    return walk(schema)


def load_all() -> dict[str, ToolSpec]:
    """Import tool modules (they self-register)."""
    from app.tools import action_tools, knowledge_tools, patch_tools, sandbox_tools  # noqa: F401
    return REGISTRY
