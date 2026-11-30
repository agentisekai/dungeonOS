"""System 1 fast-path triage router and epistemic circuit breaker for Dungeon OS.

Stdlib-only module (zero third-party runtime dependencies) implementing:
- Strict frozen ontology dataclasses (`QueryRouteDecision`, `FileTriageDecision`,
  `EpistemicCheckResult`) with fail-closed `__post_init__` validation.
- `System1Router`, resolving role aliases from `infra/bifrost/aliases.json`
  (`system-1-fast` -> Ollama `gemma3:270m`, `system-1-guard` -> `Kev-4B`) with
  an injectable `transport_fn` for deterministic offline testing.
"""

from __future__ import annotations

import json
import math
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

VALID_QUERY_ROUTES: tuple[str, ...] = (
    "local_code",
    "visual_sheet",
    "web_mine",
    "direct_answer",
)

EPISTEMIC_CONFIDENCE_FLOOR: float = 0.72
DEFAULT_ALIASES_PATH: Path = (
    Path(__file__).resolve().parent.parent / "infra" / "bifrost" / "aliases.json"
)
DEFAULT_TIMEOUT_SEC: float = 15.0
MAX_PREVIEW_CHARS: int = 4000

TransportFn = Callable[[str, dict[str, Any]], dict[str, Any]]

_CLASSIFY_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "route": {
            "type": "string",
            "enum": list(VALID_QUERY_ROUTES),
        },
        "confidence": {
            "type": "number",
        },
    },
    "required": ["route", "confidence"],
    "additionalProperties": False,
}

_TRIAGE_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "signal_score": {"type": "number"},
        "domain": {"type": "string"},
        "doc_type": {"type": "string"},
        "jurisdiction": {"type": ["string", "null"]},
        "should_embed": {"type": "boolean"},
    },
    "required": ["signal_score", "domain", "doc_type", "jurisdiction"],
    "additionalProperties": False,
}

_EPISTEMIC_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "passed": {"type": "boolean"},
        "confidence": {"type": "number"},
        "trigger_fallback": {"type": "boolean"},
        "reason": {"type": "string"},
    },
    "required": ["passed", "confidence", "reason"],
    "additionalProperties": False,
}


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


def _validate_non_empty_str(value: Any, field_name: str) -> str:
    """Validate that `value` is a non-empty, non-whitespace string."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string, got {value!r}")
    return value


@dataclass(frozen=True)
class QueryRouteDecision:
    """System 1 fast-path routing verdict for an incoming user query."""

    route: str
    confidence: float
    latency_ms: float
    model: str = "gemma3:270m"

    def __post_init__(self) -> None:
        if not isinstance(self.route, str) or self.route not in VALID_QUERY_ROUTES:
            raise ValueError(
                f"Invalid query route {self.route!r}; must be one of {VALID_QUERY_ROUTES}"
            )
        _validate_unit_score(self.confidence, "confidence")
        _validate_non_negative_float(self.latency_ms, "latency_ms")
        _validate_non_empty_str(self.model, "model")


@dataclass(frozen=True)
class FileTriageDecision:
    """System 1 pre-ingestion file triage verdict."""

    signal_score: float
    domain: str
    doc_type: str
    jurisdiction: str | None
    should_embed: bool
    latency_ms: float = 0.0

    def __post_init__(self) -> None:
        _validate_unit_score(self.signal_score, "signal_score")
        _validate_non_empty_str(self.domain, "domain")
        _validate_non_empty_str(self.doc_type, "doc_type")
        if self.jurisdiction is not None:
            _validate_non_empty_str(self.jurisdiction, "jurisdiction")
        if not isinstance(self.should_embed, bool):
            raise ValueError(
                f"should_embed must be a bool, got {self.should_embed!r}"
            )
        _validate_non_negative_float(self.latency_ms, "latency_ms")


@dataclass(frozen=True)
class EpistemicCheckResult:
    """Post-retrieval epistemic verification verdict and circuit-breaker state."""

    passed: bool
    confidence: float
    trigger_fallback: bool
    reason: str
    latency_ms: float = 0.0

    def __post_init__(self) -> None:
        if not isinstance(self.passed, bool):
            raise ValueError(f"passed must be a bool, got {self.passed!r}")
        _validate_unit_score(self.confidence, "confidence")
        if not isinstance(self.trigger_fallback, bool):
            raise ValueError(
                f"trigger_fallback must be a bool, got {self.trigger_fallback!r}"
            )
        _validate_non_empty_str(self.reason, "reason")
        _validate_non_negative_float(self.latency_ms, "latency_ms")
        if (
            self.confidence < EPISTEMIC_CONFIDENCE_FLOOR or self.passed is False
        ) and not self.trigger_fallback:
            raise ValueError(
                "Epistemic circuit-breaker invariant violated: trigger_fallback "
                f"must be True when confidence ({self.confidence}) < "
                f"{EPISTEMIC_CONFIDENCE_FLOOR} or passed is False"
            )


@dataclass(frozen=True)
class RoleAliasConfig:
    """Resolved logical role definition from `infra/bifrost/aliases.json`."""

    role: str
    provider: str
    node: str
    endpoint: str
    model: str
    target_latency_ms: float | None = None
    purpose: str = ""

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.role, "role")
        _validate_non_empty_str(self.provider, "provider")
        _validate_non_empty_str(self.node, "node")
        _validate_non_empty_str(self.endpoint, "endpoint")
        _validate_non_empty_str(self.model, "model")


def load_role_aliases(
    aliases_path: Path | str | None = None,
) -> dict[str, RoleAliasConfig]:
    """Load and validate logical model role aliases from JSON."""
    path = Path(aliases_path) if aliases_path is not None else DEFAULT_ALIASES_PATH
    raw_text = path.read_text(encoding="utf-8")
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Malformed aliases JSON at {path}: {exc}") from exc

    if not isinstance(data, dict) or not isinstance(data.get("roles"), dict):
        raise ValueError(f"Aliases file {path} must contain a top-level 'roles' object")

    resolved: dict[str, RoleAliasConfig] = {}
    for role_name, cfg in data["roles"].items():
        if not isinstance(cfg, dict):
            raise ValueError(f"Role {role_name!r} entry must be a JSON object")
        for req_key in ("provider", "node", "endpoint", "model"):
            if req_key not in cfg:
                raise ValueError(
                    f"Role {role_name!r} missing required key {req_key!r}"
                )
        target_ms = cfg.get("target_latency_ms")
        resolved[role_name] = RoleAliasConfig(
            role=role_name,
            provider=cfg["provider"],
            node=cfg["node"],
            endpoint=cfg["endpoint"],
            model=cfg["model"],
            target_latency_ms=float(target_ms) if target_ms is not None else None,
            purpose=str(cfg.get("purpose", "")),
        )
    return resolved


def _urllib_post_json(
    url: str, payload: dict[str, Any], timeout_sec: float = DEFAULT_TIMEOUT_SEC
) -> dict[str, Any]:
    """POST JSON payload via stdlib `urllib.request` and return parsed JSON object."""
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        raw = resp.read().decode("utf-8")
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Non-JSON response from {url}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError(
            f"Expected JSON object from {url}, got {type(parsed).__name__}"
        )
    return parsed


def _extract_model_text(response: Any) -> str:
    """Extract raw assistant text content from Ollama or OpenAI-compatible payloads."""
    if not isinstance(response, dict):
        raise ValueError(
            f"Transport response must be a dict, got {type(response).__name__}"
        )

    # Ollama /api/chat shape: {"message": {"role": "assistant", "content": "..."}}
    message = response.get("message")
    if isinstance(message, dict) and isinstance(message.get("content"), str):
        return message["content"]

    # Ollama /api/generate shape: {"response": "..."}
    if isinstance(response.get("response"), str):
        return response["response"]

    # OpenAI-compatible /v1/chat/completions shape
    choices = response.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict):
            msg = first.get("message")
            if isinstance(msg, dict) and isinstance(msg.get("content"), str):
                return msg["content"]
            if isinstance(first.get("text"), str):
                return first["text"]

    raise ValueError(
        "Malformed model response envelope: missing Ollama 'message.content'/'response' "
        "or OpenAI 'choices[0].message.content'"
    )


def _parse_json_object(raw_text: str) -> dict[str, Any]:
    """Strictly parse a JSON object from model output; fail closed on malformed JSON."""
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise ValueError("Model returned empty output; expected JSON object")

    text = raw_text.strip()
    if text.startswith("```") and text.endswith("```"):
        lines = text.splitlines()
        if len(lines) >= 3:
            text = "\n".join(lines[1:-1]).strip()

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Malformed JSON from System 1 model: {exc}") from exc

    if not isinstance(parsed, dict):
        raise ValueError(
            f"Expected JSON object from System 1 model, got {type(parsed).__name__}"
        )
    return parsed


class System1Router:
    """System 1 fast-path router, file triager, and epistemic circuit breaker."""

    def __init__(
        self,
        aliases_path: Path | str | None = None,
        transport_fn: TransportFn | None = None,
        timeout_sec: float = DEFAULT_TIMEOUT_SEC,
        fast_role: str = "system-1-fast",
        guard_role: str = "system-1-guard",
    ) -> None:
        self.aliases_path = (
            Path(aliases_path) if aliases_path is not None else DEFAULT_ALIASES_PATH
        )
        self.timeout_sec = _validate_non_negative_float(timeout_sec, "timeout_sec")
        self.roles: dict[str, RoleAliasConfig] = load_role_aliases(self.aliases_path)

        if fast_role not in self.roles:
            raise ValueError(
                f"Required fast role {fast_role!r} not found in {self.aliases_path}"
            )
        if guard_role not in self.roles:
            raise ValueError(
                f"Required guard role {guard_role!r} not found in {self.aliases_path}"
            )

        self.fast_config: RoleAliasConfig = self.roles[fast_role]
        self.guard_config: RoleAliasConfig = self.roles[guard_role]
        self._transport: TransportFn = (
            transport_fn
            if transport_fn is not None
            else lambda url, payload: _urllib_post_json(
                url, payload, timeout_sec=self.timeout_sec
            )
        )

    def resolve_role(self, role_name: str) -> RoleAliasConfig:
        """Return the resolved alias configuration for `role_name`."""
        if role_name not in self.roles:
            raise KeyError(f"Unknown role alias: {role_name!r}")
        return self.roles[role_name]

    def _build_request(
        self,
        role: RoleAliasConfig,
        system_prompt: str,
        user_prompt: str,
        json_schema: dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        base = role.endpoint.rstrip("/")
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        if role.provider == "ollama":
            url = f"{base}/api/chat"
            payload: dict[str, Any] = {
                "model": role.model,
                "messages": messages,
                "stream": False,
                "format": json_schema,
                "options": {"temperature": 0.0},
            }
            return url, payload

        if role.provider in ("openai_compatible", "openrouter"):
            url = f"{base}/chat/completions"
            payload = {
                "model": role.model,
                "messages": messages,
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
            }
            return url, payload

        raise ValueError(f"Unsupported provider {role.provider!r} for role {role.role!r}")

    def _invoke_json(
        self,
        role: RoleAliasConfig,
        system_prompt: str,
        user_prompt: str,
        json_schema: dict[str, Any],
    ) -> tuple[dict[str, Any], float]:
        url, payload = self._build_request(
            role=role,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            json_schema=json_schema,
        )
        t0 = time.perf_counter()
        raw_response = self._transport(url, payload)
        latency_ms = (time.perf_counter() - t0) * 1000.0
        content_text = _extract_model_text(raw_response)
        parsed = _parse_json_object(content_text)
        return parsed, latency_ms

    def classify_query(self, query: str) -> QueryRouteDecision:
        """Route a user query to one of `VALID_QUERY_ROUTES` via `system-1-fast`."""
        _validate_non_empty_str(query, "query")
        system_prompt = (
            "You are a strict query router. Classify the user query into exactly one route:\n"
            '- "local_code": programming, repository files, tests, configs, CLI, local codebase.\n'
            '- "visual_sheet": architectural plans, PDF sheets, drawings, blueprints, diagrams, floor plans.\n'
            '- "web_mine": current news, external documentation, live prices, online lookup.\n'
            '- "direct_answer": general knowledge, simple math, definitions needing no retrieval.\n'
            'Respond ONLY with JSON: {"route": "<one of the four routes>", "confidence": <float 0.0 to 1.0>}.'
        )
        user_prompt = f"Query: {query.strip()}"
        data, latency_ms = self._invoke_json(
            role=self.fast_config,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            json_schema=_CLASSIFY_JSON_SCHEMA,
        )

        missing = [k for k in ("route", "confidence") if k not in data]
        if missing:
            raise ValueError(
                f"classify_query response missing required keys: {missing}"
            )

        confidence = _validate_unit_score(data["confidence"], "confidence")
        return QueryRouteDecision(
            route=data["route"],
            confidence=confidence,
            latency_ms=latency_ms,
            model=self.fast_config.model,
        )

    def triage_file(
        self,
        rel_path: str,
        content_preview: str,
        signal_threshold: float = 0.5,
    ) -> FileTriageDecision:
        """Score a candidate file before embedding via `system-1-fast`."""
        _validate_non_empty_str(rel_path, "rel_path")
        if not isinstance(content_preview, str):
            raise ValueError(
                f"content_preview must be a str, got {type(content_preview).__name__}"
            )
        threshold = _validate_unit_score(signal_threshold, "signal_threshold")

        system_prompt = (
            "You are a pre-ingestion document triager. Score information density from 0.0 (junk/boilerplate) "
            "to 1.0 (high-value engineering, code, legal, or specification document).\n"
            "Respond ONLY with JSON containing:\n"
            '- "signal_score": float between 0.0 and 1.0\n'
            '- "domain": concise non-empty domain label (e.g. "engineering", "code", "zoning", "finance", "noise")\n'
            '- "doc_type": concise non-empty document type (e.g. "python_module", "plan_sheet", "statute", "log")\n'
            '- "jurisdiction": string jurisdiction if legal/regulatory, otherwise null\n'
            '- "should_embed": boolean'
        )
        preview_slice = content_preview[:MAX_PREVIEW_CHARS]
        user_prompt = f"Path: {rel_path}\nPreview:\n{preview_slice}"
        data, latency_ms = self._invoke_json(
            role=self.fast_config,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            json_schema=_TRIAGE_JSON_SCHEMA,
        )

        missing = [k for k in ("signal_score", "domain", "doc_type") if k not in data]
        if missing:
            raise ValueError(f"triage_file response missing required keys: {missing}")

        signal_score = _validate_unit_score(data["signal_score"], "signal_score")
        raw_jurisdiction = data.get("jurisdiction")
        if raw_jurisdiction is None:
            jurisdiction: str | None = None
        elif isinstance(raw_jurisdiction, str):
            cleaned = raw_jurisdiction.strip()
            jurisdiction = (
                None
                if (not cleaned or cleaned.lower() in ("null", "none", "n/a"))
                else cleaned
            )
        else:
            raise ValueError(
                f"jurisdiction must be a string or null, got {raw_jurisdiction!r}"
            )

        raw_should_embed = data.get("should_embed")
        if raw_should_embed is not None and not isinstance(raw_should_embed, bool):
            raise ValueError(
                f"should_embed must be a bool when provided, got {raw_should_embed!r}"
            )

        # Gate strictly on signal_threshold: low-signal files never embed.
        should_embed = (signal_score >= threshold) and (
            True if raw_should_embed is None else raw_should_embed
        )

        return FileTriageDecision(
            signal_score=signal_score,
            domain=data["domain"],
            doc_type=data["doc_type"],
            jurisdiction=jurisdiction,
            should_embed=should_embed,
            latency_ms=latency_ms,
        )

    def verify_epistemic(
        self,
        query: str,
        retrieved_chunks: list[str],
        min_confidence: float = EPISTEMIC_CONFIDENCE_FLOOR,
    ) -> EpistemicCheckResult:
        """Verify whether retrieved chunks ground the query via `system-1-guard`."""
        _validate_non_empty_str(query, "query")
        if not isinstance(retrieved_chunks, list) or any(
            not isinstance(c, str) for c in retrieved_chunks
        ):
            raise ValueError("retrieved_chunks must be a list of strings")
        threshold = _validate_unit_score(min_confidence, "min_confidence")

        if not retrieved_chunks or not any(c.strip() for c in retrieved_chunks):
            return EpistemicCheckResult(
                passed=False,
                confidence=0.0,
                trigger_fallback=True,
                reason="No non-empty retrieved chunks available to ground query.",
                latency_ms=0.0,
            )

        system_prompt = (
            "You are an epistemic verifier. Determine whether the retrieved evidence chunks "
            "sufficiently and accurately answer the user query without hallucination.\n"
            "Respond ONLY with JSON containing:\n"
            '- "passed": boolean\n'
            '- "confidence": float between 0.0 and 1.0\n'
            '- "trigger_fallback": boolean\n'
            '- "reason": concise non-empty explanation'
        )
        formatted_chunks = "\n\n".join(
            f"[Chunk {idx + 1}]\n{chunk}"
            for idx, chunk in enumerate(retrieved_chunks)
        )
        user_prompt = f"Query: {query.strip()}\n\nRetrieved Chunks:\n{formatted_chunks}"
        data, latency_ms = self._invoke_json(
            role=self.guard_config,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            json_schema=_EPISTEMIC_JSON_SCHEMA,
        )

        missing = [k for k in ("passed", "confidence", "reason") if k not in data]
        if missing:
            raise ValueError(
                f"verify_epistemic response missing required keys: {missing}"
            )

        raw_passed = data["passed"]
        if not isinstance(raw_passed, bool):
            raise ValueError(f"passed must be a bool, got {raw_passed!r}")

        confidence = _validate_unit_score(data["confidence"], "confidence")
        reason = _validate_non_empty_str(data["reason"], "reason")

        raw_fallback = data.get("trigger_fallback")
        if raw_fallback is not None and not isinstance(raw_fallback, bool):
            raise ValueError(
                f"trigger_fallback must be a bool when provided, got {raw_fallback!r}"
            )

        effective_passed = raw_passed and (confidence >= threshold)
        # Circuit breaker: always trip fallback below 0.72 floor, below min_confidence, or on failure.
        trigger_fallback = (
            (not effective_passed)
            or (confidence < EPISTEMIC_CONFIDENCE_FLOOR)
            or (confidence < threshold)
            or bool(raw_fallback)
        )

        return EpistemicCheckResult(
            passed=effective_passed,
            confidence=confidence,
            trigger_fallback=trigger_fallback,
            reason=reason,
            latency_ms=latency_ms,
        )
