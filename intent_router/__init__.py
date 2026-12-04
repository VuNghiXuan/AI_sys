from __future__ import annotations
from typing import Any
__all__ = ["IntentRoutingResult", "route_intent_query"]
def __getattr__(name: str) -> Any:
 if name in __all__:
  from .pipeline import IntentRoutingResult, route_intent_query
  return IntentRoutingResult if name == "IntentRoutingResult" else route_intent_query
 raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
