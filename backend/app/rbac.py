"""Permission matrix for human (HTTP) actions. Single source of truth.

Agent tool calls are authorized separately in app/agent/policy.py, which reuses
ROLE_PERMISSIONS for the approval-binding check.
"""
from enum import StrEnum


class Role(StrEnum):
    REQUESTER = "requester"
    ENGINEER = "engineer"
    PRODUCT_MANAGER = "product_manager"
    ADMIN = "admin"


ALL = frozenset(Role)
STAFF = frozenset({Role.ENGINEER, Role.PRODUCT_MANAGER, Role.ADMIN})

PERMISSIONS: dict[str, frozenset[Role]] = {
    "issues:create": ALL,
    "issues:read_all": STAFF,          # requesters only see their own issues
    "issues:manage": STAFF,
    "classification:override": STAFF,
    "approvals:read": ALL,
    "approvals:decide:create_pull_request": frozenset({Role.ENGINEER, Role.ADMIN}),
    "approvals:decide:prd_signoff": frozenset({Role.PRODUCT_MANAGER, Role.ADMIN}),
    "approvals:decide:policy_exception": frozenset({Role.ADMIN}),
    "prds:read": ALL,
    "prds:feedback": ALL,
    "prds:manage": frozenset({Role.PRODUCT_MANAGER, Role.ADMIN}),
    "conflicts:resolve": frozenset({Role.PRODUCT_MANAGER, Role.ADMIN}),
    "tickets:read": STAFF,
    "tickets:update": STAFF,
    "knowledge:read": ALL,
    "knowledge:manage": STAFF,
    "sandbox:read": STAFF,
    "sandbox:run": frozenset({Role.ENGINEER, Role.ADMIN}),
    "audit:read": STAFF,
    "metrics:read": STAFF,
    "org:read": ALL,
    "org:manage": frozenset({Role.ADMIN}),
}


def role_has(role: str, permission: str) -> bool:
    allowed = PERMISSIONS.get(permission)
    if allowed is None:
        raise KeyError(f"Unknown permission {permission!r}")  # typo guard: fail closed and loudly
    return Role(role) in allowed


def permissions_for(role: str) -> list[str]:
    return sorted(p for p, roles in PERMISSIONS.items() if Role(role) in roles)


def approval_roles(kind: str) -> list[str]:
    return sorted(r.value for r in PERMISSIONS[f"approvals:decide:{kind}"])
