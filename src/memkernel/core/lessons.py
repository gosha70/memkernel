# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""Harness² lessons (memkernel-0-19-experience-library): the ``lesson`` object's rules, identity and storage keys.

A lesson is a memory of type ``lesson`` whose proposed edit is the content and whose fields are one ``Lesson``. This
module checks a caller's ``lesson`` and ``lesson_filter`` objects at the boundary (D10), computes a lesson's identity
(FR-010) and maps a ``Lesson`` to and from scalar ChromaDB metadata (D7). It imports no adapter.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from memkernel.core.models import Lesson, LessonFilter

if TYPE_CHECKING:
    from collections.abc import Mapping

logger = logging.getLogger(__name__)

DECISION_ACCEPTED = "accepted"
LESSON_DECISIONS: tuple[str, ...] = (DECISION_ACCEPTED, "rejected", "deferred")
LESSON_APPLICABILITY: tuple[str, ...] = ("general", "domain", "repo")
APPLICABILITY_REPO = "repo"
# A lesson with one of these decisions is written long-term and never purged (D9): what did not work, or waits for
# review, is evidence a later task must still find.
LESSON_LONG_TERM_DECISIONS: frozenset[str] = frozenset({"rejected", "deferred"})
LESSON_SCHEMA_VERSIONS: tuple[str, ...] = ("1",)  # the versions memkernel reads (D6)

# The lesson object's field names (FR-001, D3, P4).
FIELD_COMPONENT = "component"
FIELD_TASK_TYPE = "task_type"
FIELD_REPO = "repo"
FIELD_DECISION = "decision"
FIELD_APPLICABILITY = "applicability"
FIELD_CONFIDENCE = "confidence"
FIELD_EXPIRES_AT = "expires_at"
FIELD_TASK_REF = "task_ref"
FIELD_EVIDENCE = "evidence"
FIELD_EVIDENCE_SCHEMAS = "evidence_schemas"
FIELD_SCHEMA_VERSION = "schema_version"
FIELD_REVIEWED_BY = "reviewed_by"
FIELD_CREATED_AT = "created_at"  # memkernel's, never the caller's (FR-001)
FIELD_MIN_CONFIDENCE = "min_confidence"  # lesson_filter only

_TEXT_FIELDS = (FIELD_COMPONENT, FIELD_TASK_TYPE, FIELD_REPO, FIELD_TASK_REF, FIELD_REVIEWED_BY)
LESSON_FIELDS: frozenset[str] = frozenset(
    {
        *_TEXT_FIELDS,
        FIELD_DECISION,
        FIELD_APPLICABILITY,
        FIELD_CONFIDENCE,
        FIELD_EXPIRES_AT,
        FIELD_EVIDENCE,
        FIELD_EVIDENCE_SCHEMAS,
        FIELD_SCHEMA_VERSION,
    }
)
LESSON_FILTER_FIELDS: frozenset[str] = frozenset(
    {FIELD_COMPONENT, FIELD_TASK_TYPE, FIELD_REPO, FIELD_DECISION, FIELD_APPLICABILITY, FIELD_MIN_CONFIDENCE}
)

# ChromaDB metadata keys (plan, "Storage"): one scalar per field, prefixed so no other record's key collides. Evidence
# and its schema versions are JSON-encoded strings (D7), so a reference may hold any character, commas included.
LESSON_KEY_PREFIX = "lesson_"
LESSON_IDENTITY_KEY = f"{LESSON_KEY_PREFIX}identity"
_TEXT_KEYS = {name: f"{LESSON_KEY_PREFIX}{name}" for name in (*_TEXT_FIELDS, FIELD_DECISION, FIELD_APPLICABILITY)}
LESSON_COMPONENT_KEY = _TEXT_KEYS[FIELD_COMPONENT]
LESSON_CONFIDENCE_KEY = f"{LESSON_KEY_PREFIX}{FIELD_CONFIDENCE}"
LESSON_EXPIRES_AT_KEY = f"{LESSON_KEY_PREFIX}{FIELD_EXPIRES_AT}"
LESSON_EVIDENCE_KEY = f"{LESSON_KEY_PREFIX}{FIELD_EVIDENCE}"
LESSON_EVIDENCE_SCHEMAS_KEY = f"{LESSON_KEY_PREFIX}{FIELD_EVIDENCE_SCHEMAS}"
LESSON_SCHEMA_VERSION_KEY = f"{LESSON_KEY_PREFIX}{FIELD_SCHEMA_VERSION}"
LESSON_CREATED_AT_KEY = f"{LESSON_KEY_PREFIX}{FIELD_CREATED_AT}"


def _text(obj: Mapping[str, Any], name: str) -> str:
    value = obj.get(name, "")
    if not isinstance(value, str):
        raise ValueError(f"lesson {name} must be a string, got {type(value).__name__}")
    return value


def _one_of(obj: Mapping[str, Any], name: str, allowed: tuple[str, ...], *, required: bool) -> str:
    value = _text(obj, name)
    if not value and required:
        raise ValueError(f"lesson {name} is required; expected one of {', '.join(allowed)}")
    if value and value not in allowed:
        raise ValueError(f"lesson {name} {value!r} is not one of {', '.join(allowed)}")
    return value


def _unit_interval(obj: Mapping[str, Any], name: str) -> float | None:
    value = obj.get(name)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError(f"lesson {name} must be a number in [0, 1], got {value!r}")
    return float(value)


def _unknown_keys(obj: object, allowed: frozenset[str], what: str) -> Mapping[str, Any]:
    if not isinstance(obj, dict):
        raise ValueError(f"{what} must be an object, got {type(obj).__name__}")
    unknown = sorted(str(key) for key in obj if key not in allowed)
    if unknown:
        raise ValueError(f"{what} has unknown keys {unknown}; expected only {sorted(allowed)}")
    return obj


def parse_expires_at(value: object) -> datetime:
    """An ISO 8601 time with a time zone, converted to UTC (FR-001); a past time is accepted (D10, D11)."""
    if not isinstance(value, str):
        raise ValueError(f"lesson expires_at must be an ISO 8601 string, got {type(value).__name__}")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"lesson expires_at {value!r} is not an ISO 8601 time") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"lesson expires_at {value!r} has no time zone")
    return parsed.astimezone(UTC)


def parse_lesson(obj: object) -> Lesson:
    """A caller's ``lesson`` object as a ``Lesson``, or ``ValueError`` naming the rule it breaks (D10)."""
    if isinstance(obj, dict) and FIELD_CREATED_AT in obj:
        raise ValueError("lesson created_at is set by memkernel when the lesson is first written; do not pass it")
    fields = _unknown_keys(obj, LESSON_FIELDS, "lesson")
    component = _text(fields, FIELD_COMPONENT)
    if not component.strip():
        raise ValueError("lesson component is required and must not be empty")
    applicability = _one_of(fields, FIELD_APPLICABILITY, LESSON_APPLICABILITY, required=True)
    repo = _text(fields, FIELD_REPO)
    if applicability == APPLICABILITY_REPO and not repo:
        raise ValueError("lesson repo is required when applicability is 'repo'")
    schema_version = _one_of(fields, FIELD_SCHEMA_VERSION, LESSON_SCHEMA_VERSIONS, required=True)
    evidence = fields.get(FIELD_EVIDENCE, [])
    if not isinstance(evidence, list) or not all(isinstance(ref, str) for ref in evidence):
        raise ValueError("lesson evidence must be a list of strings")
    schemas = fields.get(FIELD_EVIDENCE_SCHEMAS, {})
    if not isinstance(schemas, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in schemas.items()):
        raise ValueError("lesson evidence_schemas must be an object of strings to strings")
    expires = fields.get(FIELD_EXPIRES_AT)
    return Lesson(
        component=component,
        task_type=_text(fields, FIELD_TASK_TYPE),
        repo=repo,
        decision=_one_of(fields, FIELD_DECISION, LESSON_DECISIONS, required=True),
        applicability=applicability,
        confidence=_unit_interval(fields, FIELD_CONFIDENCE),
        expires_at=parse_expires_at(expires) if expires is not None else None,
        task_ref=_text(fields, FIELD_TASK_REF),
        evidence=list(evidence),
        evidence_schemas=dict(schemas),
        schema_version=schema_version,
        reviewed_by=_text(fields, FIELD_REVIEWED_BY),
    )


def parse_lesson_filter(obj: object) -> LessonFilter:
    """A caller's ``lesson_filter`` object as a ``LessonFilter``, or ``ValueError`` naming the rule it breaks (D10)."""
    fields = _unknown_keys(obj, LESSON_FILTER_FIELDS, "lesson_filter")
    return LessonFilter(
        component=_text(fields, FIELD_COMPONENT) or None,
        task_type=_text(fields, FIELD_TASK_TYPE) or None,
        repo=_text(fields, FIELD_REPO) or None,
        decision=_one_of(fields, FIELD_DECISION, LESSON_DECISIONS, required=False) or None,
        applicability=_one_of(fields, FIELD_APPLICABILITY, LESSON_APPLICABILITY, required=False) or None,
        min_confidence=_unit_interval(fields, FIELD_MIN_CONFIDENCE),
    )


def lesson_filter_conditions(lesson_filter: LessonFilter) -> list[dict[str, Any]]:
    """The store conditions for a ``lesson_filter`` (FR-003, P3): each set field's key equal to its value, and
    ``min_confidence`` as ``$gte`` (inclusive), which a lesson without a confidence never passes (SC-3)."""
    fields = lesson_filter.model_dump(exclude={FIELD_MIN_CONFIDENCE}, exclude_none=True)
    conditions: list[dict[str, Any]] = [{_TEXT_KEYS[name]: value} for name, value in sorted(fields.items())]
    if lesson_filter.min_confidence is not None:
        conditions.append({LESSON_CONFIDENCE_KEY: {"$gte": lesson_filter.min_confidence}})
    return conditions


def _canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def lesson_identity(content_hash: str, lesson: Lesson, scope: str, supersedes: str | None) -> str:
    """FR-010: the SHA-256 of the content's canonical hash, the lesson without ``created_at`` (keys sorted, lists in
    order), the scope and the ``supersedes`` target (``""`` for none)."""
    fields = lesson.model_dump(mode="json", exclude={FIELD_CREATED_AT})
    payload = {"content": content_hash, "lesson": fields, "scope": scope, "supersedes": supersedes or ""}
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def lesson_to_metadata(lesson: Lesson, identity: str) -> dict[str, str | float]:
    """The lesson's scalar metadata keys. An absent confidence or expiry writes no key (FR-001's defaults)."""
    metadata: dict[str, str | float] = {key: getattr(lesson, name) for name, key in _TEXT_KEYS.items()}
    metadata[LESSON_SCHEMA_VERSION_KEY] = lesson.schema_version
    metadata[LESSON_EVIDENCE_KEY] = _canonical_json(lesson.evidence)
    metadata[LESSON_EVIDENCE_SCHEMAS_KEY] = _canonical_json(lesson.evidence_schemas)
    metadata[LESSON_IDENTITY_KEY] = identity
    if lesson.confidence is not None:
        metadata[LESSON_CONFIDENCE_KEY] = lesson.confidence
    if lesson.expires_at is not None:
        metadata[LESSON_EXPIRES_AT_KEY] = lesson.expires_at.isoformat()
    if lesson.created_at is not None:
        metadata[LESSON_CREATED_AT_KEY] = lesson.created_at.isoformat()
    return metadata


# A damaged stored value loads with its default and is logged; it never makes the record unreadable.


def _decoded(meta: Mapping[str, Any], key: str, expected: type[list[Any]] | type[dict[str, Any]]) -> Any:
    """A JSON-encoded metadata value of type ``expected``; absent or damaged, empty."""
    raw = meta.get(key)
    if not raw:
        return expected()
    try:
        value = json.loads(str(raw))
    except ValueError:
        value = None
    if not isinstance(value, expected):
        logger.warning("lesson metadata %s is not a JSON %s; loading it empty", key, expected.__name__)
        return expected()
    return value


def _stored_time(meta: Mapping[str, Any], key: str) -> datetime | None:
    """A stored ISO 8601 time in UTC (one without a time zone is read as UTC); absent or damaged, None."""
    raw = meta.get(key)
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(str(raw))
    except ValueError:
        logger.warning("lesson metadata %s is not an ISO 8601 time; loading it as none", key)
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _stored_confidence(meta: Mapping[str, Any]) -> float | None:
    """The stored confidence; absent or damaged, None."""
    raw = meta.get(LESSON_CONFIDENCE_KEY)
    if raw is None:
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = math.nan
    if not math.isfinite(value):
        logger.warning("lesson metadata %s is not a finite number; loading it as none", LESSON_CONFIDENCE_KEY)
        return None
    return value


def lesson_from_metadata(meta: Mapping[str, Any]) -> Lesson:
    """A stored lesson's ``Lesson``, read by the Chroma adapter; every absent key loads with FR-001's default."""
    return Lesson(
        **{name: str(meta.get(key) or "") for name, key in _TEXT_KEYS.items()},
        schema_version=str(meta.get(LESSON_SCHEMA_VERSION_KEY) or ""),
        confidence=_stored_confidence(meta),
        expires_at=_stored_time(meta, LESSON_EXPIRES_AT_KEY),
        evidence=[str(ref) for ref in _decoded(meta, LESSON_EVIDENCE_KEY, list)],
        evidence_schemas={str(k): str(v) for k, v in _decoded(meta, LESSON_EVIDENCE_SCHEMAS_KEY, dict).items()},
        created_at=_stored_time(meta, LESSON_CREATED_AT_KEY),
    )
