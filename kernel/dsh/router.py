"""Headless query router and epistemic escalation pipeline for Dungeon OS.

Stdlib-only module (zero third-party runtime dependencies) binding:
- System 1 query classification (`System1Router.classify_query`)
- Pluggable route handlers (`local_code`, `visual_sheet`, `web_mine`, `direct_answer`)
- Epistemic circuit breaker (`System1Router.verify_epistemic`) with single-hop fallback
- Deterministic execution trace (`RouteExecutionTrace`) and headless CLI entrypoint.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
import json
import math
import sys
import time
from typing import Any

from dsh.system1 import (
    EPISTEMIC_CONFIDENCE_FLOOR,
    VALID_QUERY_ROUTES,
    EpistemicCheckResult,
    QueryRouteDecision,
    System1Router,
)

RouteHandler = Callable[[str], "RouteHandlerResult"]


def _validate_non_empty_str(value: Any, field_name: str) -> str:
    """Validate that `value` is a non-empty, non-whitespace string."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string, got {value!r}")
    return value


def _validate_non_negative_float(value: Any, field_name: str) -> float:
    """Validate that `value` is a finite number >= 0.0 (rejecting bools)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(
            f"{field_name} must be a finite non-negative number, got {value!r}"
        )
    fval = float(value)
    if not math.isfinite(fval) or fval < 0.0:
        raise ValueError(f"{field_name} must be >= 0.0, got {value!r}")
    return fval


def _validate_unit_score(value: Any, field_name: str) -> float:
    """Validate that `value` is a finite number in [0.0, 1.0] (rejecting bools)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(
            f"{field_name} must be a finite number in [0.0, 1.0], got {value!r}"
        )
    fval = float(value)
    if not math.isfinite(fval) or fval < 0.0 or fval > 1.0:
        raise ValueError(
            f"{field_name} must be within [0.0, 1.0], got {value!r}"
        )
    return fval


def _validate_route(route: Any, field_name: str = "route") -> str:
    """Validate that `route` is a string in `VALID_QUERY_ROUTES`."""
    if not isinstance(route, str) or route not in VALID_QUERY_ROUTES:
        raise ValueError(
            f"Invalid {field_name} {route!r}; must be one of {VALID_QUERY_ROUTES}"
        )
    return route


def _validate_chunks(chunks: Any, field_name: str = "chunks") -> tuple[str, ...]:
    """Validate that `chunks` is a tuple of strings."""
    if not isinstance(chunks, tuple) or any(not isinstance(c, str) for c in chunks):
        raise ValueError(f"{field_name} must be a tuple of strings, got {chunks!r}")
    return chunks


@dataclass(frozen=True)
class RouteHandlerResult:
    """Output returned by a pluggable route handler."""

    route: str
    answer: str
    chunks: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _validate_route(self.route, "route")
        if not isinstance(self.answer, str):
            raise ValueError(
                f"answer must be a string, got {type(self.answer).__name__}"
            )
        _validate_chunks(self.chunks, "chunks")
        if not isinstance(self.metadata, dict):
            raise ValueError(
                f"metadata must be a dict, got {type(self.metadata).__name__}"
            )


@dataclass(frozen=True)
class RouteExecutionTrace:
    """Immutable audit trace for a single headless query execution."""

    query: str
    decision: QueryRouteDecision
    final_route: str
    executed_routes: tuple[str, ...]
    answer: str
    chunks: tuple[str, ...]
    epistemic_check: EpistemicCheckResult | None
    fallback_triggered: bool
    total_latency_ms: float

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.query, "query")
        if not isinstance(self.decision, QueryRouteDecision):
            raise ValueError(
                f"decision must be a QueryRouteDecision, got {type(self.decision).__name__}"
            )
        _validate_route(self.final_route, "final_route")
        if not isinstance(self.executed_routes, tuple) or not self.executed_routes:
            raise ValueError("executed_routes must be a non-empty tuple of route names")
        for idx, route in enumerate(self.executed_routes):
            _validate_route(route, f"executed_routes[{idx}]")
        if not isinstance(self.answer, str):
            raise ValueError(
                f"answer must be a string, got {type(self.answer).__name__}"
            )
        _validate_chunks(self.chunks, "chunks")
        if self.epistemic_check is not None and not isinstance(
            self.epistemic_check, EpistemicCheckResult
        ):
            raise ValueError(
                "epistemic_check must be an EpistemicCheckResult or None, "
                f"got {type(self.epistemic_check).__name__}"
            )
        if not isinstance(self.fallback_triggered, bool):
            raise ValueError(
                f"fallback_triggered must be a bool, got {self.fallback_triggered!r}"
            )
        _validate_non_negative_float(self.total_latency_ms, "total_latency_ms")
        if (
            self.epistemic_check is not None
            and self.epistemic_check.trigger_fallback
            and not self.fallback_triggered
        ):
            raise ValueError(
                "Inconsistent fallback state: epistemic_check.trigger_fallback is True "
                "but fallback_triggered is False"
            )

    def to_dict(self) -> dict[str, Any]:
        """Return a deterministic JSON-serializable dictionary representation."""
        return {
            "query": self.query,
            "decision": asdict(self.decision),
            "final_route": self.final_route,
            "executed_routes": list(self.executed_routes),
            "answer": self.answer,
            "chunks": list(self.chunks),
            "epistemic_check": (
                asdict(self.epistemic_check)
                if self.epistemic_check is not None
                else None
            ),
            "fallback_triggered": self.fallback_triggered,
            "total_latency_ms": self.total_latency_ms,
        }


class HeadlessRouter:
    """Headless query execution pipeline with epistemic circuit-breaker escalation."""

    def __init__(
        self,
        system1: System1Router,
        handlers: Mapping[str, RouteHandler],
        fallback_route: str = "web_mine",
        min_epistemic_confidence: float = EPISTEMIC_CONFIDENCE_FLOOR,
        verify_routes: tuple[str, ...] = ("local_code", "visual_sheet"),
    ) -> None:
        if system1 is None or not (
            hasattr(system1, "classify_query") and hasattr(system1, "verify_epistemic")
        ):
            raise ValueError(
                "system1 must provide classify_query and verify_epistemic methods"
            )
        if not isinstance(handlers, Mapping):
            raise ValueError("handlers must be a mapping of route names to callables")

        validated_handlers: dict[str, RouteHandler] = {}
        for route, handler in handlers.items():
            _validate_route(route, "handlers key")
            if not callable(handler):
                raise ValueError(f"Handler for route {route!r} must be callable")
            validated_handlers[route] = handler

        _validate_route(fallback_route, "fallback_route")
        if not isinstance(verify_routes, tuple):
            raise ValueError("verify_routes must be a tuple of valid route names")
        for idx, route in enumerate(verify_routes):
            _validate_route(route, f"verify_routes[{idx}]")

        if any(r in validated_handlers for r in verify_routes):
            if fallback_route not in validated_handlers:
                raise ValueError(
                    f"Fallback route {fallback_route!r} must be registered in handlers "
                    "when any verified route is registered"
                )

        self.system1 = system1
        self._handlers = validated_handlers
        self.fallback_route = fallback_route
        self.min_epistemic_confidence = _validate_unit_score(
            min_epistemic_confidence, "min_epistemic_confidence"
        )
        self.verify_routes = verify_routes

    def route_query(self, query: str) -> RouteExecutionTrace:
        """Classify, execute, epistemically verify, and optionally escalate a query."""
        _validate_non_empty_str(query, "query")
        t0 = time.perf_counter()

        decision = self.system1.classify_query(query)
        if decision.route not in self._handlers:
            raise KeyError(
                f"No handler registered for route {decision.route!r}"
            )

        primary_result = self._handlers[decision.route](query)
        if not isinstance(primary_result, RouteHandlerResult):
            raise ValueError(
                f"Handler for route {decision.route!r} must return RouteHandlerResult"
            )

        executed_routes: list[str] = [decision.route]
        final_route = decision.route
        answer = primary_result.answer
        chunks = primary_result.chunks
        epistemic_check: EpistemicCheckResult | None = None
        fallback_triggered = False

        if decision.route in self.verify_routes:
            epistemic_check = self.system1.verify_epistemic(
                query,
                list(primary_result.chunks),
                min_confidence=self.min_epistemic_confidence,
            )
            if epistemic_check.trigger_fallback:
                if self.fallback_route not in self._handlers:
                    raise KeyError(
                        f"No handler registered for fallback route {self.fallback_route!r}"
                    )
                fallback_result = self._handlers[self.fallback_route](query)
                if not isinstance(fallback_result, RouteHandlerResult):
                    raise ValueError(
                        f"Fallback handler for route {self.fallback_route!r} "
                        "must return RouteHandlerResult"
                    )
                executed_routes.append(self.fallback_route)
                final_route = self.fallback_route
                answer = fallback_result.answer
                chunks = fallback_result.chunks
                fallback_triggered = True

        total_latency_ms = (time.perf_counter() - t0) * 1000.0
        return RouteExecutionTrace(
            query=query,
            decision=decision,
            final_route=final_route,
            executed_routes=tuple(executed_routes),
            answer=answer,
            chunks=chunks,
            epistemic_check=epistemic_check,
            fallback_triggered=fallback_triggered,
            total_latency_ms=total_latency_ms,
        )


def _build_default_router() -> HeadlessRouter:
    """Construct a default HeadlessRouter with System1Router and stub handlers."""
    system1 = System1Router()
    handlers: dict[str, RouteHandler] = {
        route: (
            lambda q, r=route: RouteHandlerResult(
                route=r,
                answer=f"[{r}] {q}",
                chunks=(),
                metadata={"mode": "default_stub"},
            )
        )
        for route in VALID_QUERY_ROUTES
    }
    return HeadlessRouter(system1=system1, handlers=handlers)


def main(argv: list[str] | None = None) -> int:
    """Headless CLI entrypoint for routing a single query."""
    parser = argparse.ArgumentParser(
        prog="dsh.router",
        description="Run the Dungeon OS headless query router.",
    )
    parser.add_argument(
        "--query",
        required=True,
        help="User query string to classify, execute, and trace.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print RouteExecutionTrace.to_dict() as JSON to stdout.",
    )

    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 1

    try:
        router = _build_default_router()
        trace = router.route_query(args.query)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(trace.to_dict(), indent=2, sort_keys=True))
    else:
        print(trace.answer)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
