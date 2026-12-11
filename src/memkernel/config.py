# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""MemKernel configuration via environment variables."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Literal

from pydantic import Field, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, EnvSettingsSource, PydanticBaseSettingsSource, SettingsConfigDict

from memkernel.core.models import ID_MAX_CHARS

if TYPE_CHECKING:
    from pydantic.fields import FieldInfo

logger = logging.getLogger(__name__)
_warned_ids: set[str] = set()  # an over-long id setting is reported once per process

ENV_PREFIX = "MEMKERNEL_"
ENV_FILE = ".env"


# The smallest recall-log file size: a record with an empty query, its filters and a session id always fits.
RECALL_LOG_MIN_BYTES = 4_096


class MemKernelSettings(BaseSettings):
    """All settings are configurable via MEMKERNEL_ prefixed env vars."""

    # Unknown keys stay forbidden (constructor typos raise), but the .env source
    # is filtered to known settings: a project .env usually holds keys for other
    # tools and must not stop the server from starting (issue #15). Misspelled
    # MEMKERNEL_ keys are reported by settings_customise_sources().
    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX, env_file=ENV_FILE)

    project_id: str = "default"
    default_session_id: str = "default"

    # ChromaDB
    chroma_persist_path: str = ".memkernel/chroma"
    chroma_collection_prefix: str = "memkernel"

    # memkernel's own state outside Chroma (memkernel-0-7): the wiki sync ledger. Resolved like
    # chroma_persist_path: a relative path is relative to the working directory of the process.
    state_dir: str = ".memkernel/state"
    # The recall log (memkernel-0-10-recall-log): off by default, because it stores query text. When on, every MCP
    # recall and every hook block that shows memories appends one line under state_dir/recall-log/<project_id>/.
    recall_log: bool = False
    recall_log_max_bytes: int = Field(default=5_000_000, ge=RECALL_LOG_MIN_BYTES)  # one log file before rotation
    recall_log_max_files: int = Field(default=10, ge=1)  # files kept, the current one included
    # Capture (memkernel-0-12-capture-core): off by default, because it reads session transcripts and stores text
    # from them. When on, normal startup reads ended sessions' transcripts and stores failed-then-fixed commands.
    capture: bool = False

    # Embedding
    embedding_model: str = "all-MiniLM-L6-v2"
    embedding_dimension: int = 384

    # Retrieval
    search_top_k: int = 5
    rrf_k: int = 60
    preview_length: int = 200

    # Chunking
    chunk_size: int = 1500  # max chars per chunk
    chunk_overlap: int = 200  # char overlap between token chunks (fallback only)

    # Documents and ask() (ADR-009)
    document_store: Literal["local"] = "local"  # where `document` bodies live
    document_summary_chars: int = 1000  # characters of the body kept in the document's summary record
    reasoner: Literal["local", "rlmstudio"] = "local"  # ReasonerPort behind ask(); falls back to local
    ask_top_k: int = 5  # chunks the local reasoner returns per ask()

    # Sources, revalidation and store health (0.4)
    project_root: str = "."  # relative `source` paths resolve under this directory; nothing outside it is read
    health_duplicate_threshold: float = (
        0.95  # cosine similarity in [0, 1] from which two long-term memories are near-duplicates
    )
    health_duplicate_limit: int = 500  # most recent long-term memories checked for near-duplicates
    health_report_limit: int = 20  # items listed per health category
    # Supersede suggestions at retain (memkernel-0-17 D3): cosine similarity from which a live record is suggested.
    # The default is calibrated for the default embedding model by eval/supersede-threshold/calibrate.py; another
    # model needs its own calibration.
    supersede_suggest_threshold: float = Field(default=0.61, ge=0.0, le=1.0)

    # Lifecycle / decay (see docs/architecture/memory-tiers.md)
    episode_ttl_days: int = 30  # base TTL for short-term `episode` memories
    observation_ttl_days: int = 7  # base TTL for short-term `observation` memories
    task_ttl_hours: int = 24  # base TTL for working-memory `task` records
    lesson_ttl_days: int = 90  # base TTL for accepted, unpromoted (short-term) `lesson` memories (memkernel-0-19 P1)
    # consolidate(lessons=True)'s lesson report (memkernel-0-19-experience-library P1, P2): accepted lessons whose
    # retention window ends within this many days; the confidence from which an accepted lesson is a promotion
    # candidate; the cosine similarity from which two lessons are reported as overlapping (uncalibrated: the
    # supersede-suggestion threshold's value, calibrated on other memories); the most recent lessons compared.
    lesson_purge_warning_days: int = Field(default=14, ge=0)
    lesson_promote_min_confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    lesson_overlap_threshold: float = Field(default=0.61, ge=0.0, le=1.0)
    lesson_overlap_scan_limit: int = Field(default=200, ge=0)
    access_boost: float = 0.5  # each recall extends TTL by this fraction of the base TTL
    recency_half_life_days: float = 7.0  # recency decay half-life for short-term memories

    # Recall scoring: final = w_relevance * fused + w_recency * recency + w_importance * importance
    recall_weight_relevance: float = 1.0
    recall_weight_recency: float = 0.3
    recall_weight_importance: float = 0.3

    # LLM wiki bridge: directory holding the markdown wiki (index.md, decisions/, ...).
    # Empty = no wiki configured; wiki_export/wiki_import then require an explicit path.
    wiki_dir: str = ""
    # Where wiki-studio patch-sets are written before promote (memkernel[wiki], ADR-010).
    # Empty = <project_root>/.memkernel/wiki-proposals; set it to request the gate explicitly.
    wiki_proposals_dir: str = ""
    # Release B part 2c (G1): auto = the gate when wiki-studio is installed, the direct writer otherwise; governed =
    # wiki-studio and a governed wiki required, refused otherwise; ungated = wiki-studio is never loaded.
    wiki_mode: Literal["auto", "governed", "ungated"] = "auto"
    wiki_export_batch: int = Field(default=10, ge=0)  # new pages per wiki_export, most important first (G3); 0 = none

    # Server
    transport: Literal["stdio", "streamable-http"] = "stdio"
    host: str = "127.0.0.1"
    port: int = 8765
    # Streamable HTTP's Host/Origin check (#148): extra host names a client may use, comma-separated, beside the ones
    # MEMKERNEL_HOST implies. Needed for a wildcard bind (0.0.0.0, ::), where clients send the machine's real name.
    allowed_hosts: str = ""

    # Correlation (memkernel-0-15-harness-foundations FR-002, D2): the harness's run, agent and task ids for every call
    # of this process; a call's own argument wins. At most ID_MAX_CHARS each: a longer value is ignored, with a warning.
    run_id: str = ""
    agent_id: str = ""
    task_id: str = ""

    @field_validator("run_id", "agent_id", "task_id")
    @classmethod
    def _id_within_limit(cls, value: str, info: ValidationInfo) -> str:
        if len(value) <= ID_MAX_CHARS:
            return value
        name = f"{ENV_PREFIX}{(info.field_name or '').upper()}"
        if name not in _warned_ids:
            _warned_ids.add(name)
            logger.warning("memkernel: %s is %d characters (limit %d) and is ignored", name, len(value), ID_MAX_CHARS)
        return ""

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Default source order with the .env source limited to known settings.

        Warns about MEMKERNEL_ keys in the environment or in .env that match no setting.
        """
        for source, origin in ((env_settings, "the environment"), (dotenv_settings, ENV_FILE)):
            for key in unknown_prefixed_keys(settings_cls, source):
                logger.warning(
                    "memkernel: unknown setting %s in %s is ignored; check the spelling against the README", key, origin
                )
        return init_settings, env_settings, KnownFieldsOnly(dotenv_settings), file_secret_settings


class KnownFieldsOnly(PydanticBaseSettingsSource):
    """Pass through only the values of ``inner`` that belong to a settings field."""

    def __init__(self, inner: PydanticBaseSettingsSource) -> None:
        super().__init__(inner.settings_cls)
        self._inner = inner

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        return self._inner.get_field_value(field, field_name)

    def __call__(self) -> dict[str, Any]:
        return {key: value for key, value in self._inner().items() if key in self.settings_cls.model_fields}


def unknown_prefixed_keys(settings_cls: type[BaseSettings], source: PydanticBaseSettingsSource) -> list[str]:
    """Return the MEMKERNEL_ keys ``source`` holds that are not fields of ``settings_cls``, upper-cased."""
    if not isinstance(source, EnvSettingsSource):
        return []
    prefix = ENV_PREFIX.lower()  # case-insensitive sources expose lower-cased keys
    return sorted(
        key.upper()
        for key in source.env_vars
        if key.lower().startswith(prefix) and key.lower()[len(prefix) :] not in settings_cls.model_fields
    )
