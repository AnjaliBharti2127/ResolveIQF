"""Applies validated patches to throwaway copies of CollectionOps and runs its tests in isolation.

Used in-process by the API in development (SANDBOX_MODE=local) and as a separate HTTP service
without secrets in production (SANDBOX_MODE=remote). See DECISION_LOG D10 and D20.
"""
