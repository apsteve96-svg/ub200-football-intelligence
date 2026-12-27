"""Vercel ASGI entrypoint for the UB200 FastAPI application."""
from ub200_intelligence.api.main import app

__all__ = ["app"]
