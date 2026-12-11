# Lesson schema, version 1

Status: implemented on `feature/171-experience-library` (specs/memkernel-0-19-experience-library, gosha70/memkernel#171).
memkernel owns this schema (the epic code-copilot-team#552, Phase 0). A lesson records one harness edit that was
proposed, tested, and accepted, rejected or deferred, and why. The README's
[Experience library](../../README.md#experience-library) section shows how a harness uses it.

## The record

A lesson is a memory of type `lesson`. Its **content is the proposed edit**; its fields are one `lesson` object,
passed to `retain` with `type="lesson"`. The memory's own fields keep their usual meaning: `scope` is who may read it
(`project` by default), `supersedes` names the lesson it replaces, and `promoted_from` the lesson it was promoted from.

| Field | Type | Required | Rule | Loaded when absent | Metadata key |
|---|---|---|---|---|---|
| `component` | string | yes | Not empty. Matched exactly by `lesson_filter`, case included, so harnesses agree on the spelling. The convention is #171's list: `system_prompt`, `guardrail`, `memory`, `tool_guidance`, `script`, `subagent`, `skill`, `plugin`. | `""` | `lesson_component` |
| `decision` | string | yes | `accepted`, `rejected` or `deferred`. Decides the tier the lesson is written in. | `""` | `lesson_decision` |
| `applicability` | string | yes | `general`, `domain` or `repo`: how widely the lesson applies. Not visibility, which is `scope`. | `""` | `lesson_applicability` |
| `schema_version` | string | yes | A version memkernel reads: `"1"`. The string, not the number `1`, which is refused. | `""` | `lesson_schema_version` |
| `repo` | string | when `applicability` is `repo` | Free text, for example `org/name`. | `""` | `lesson_repo` |
| `task_type` | string | no | Free text: the kind of task the lesson came from. | `""` | `lesson_task_type` |
| `task_ref` | string | no | Free text: the task the lesson came from. It never decides who can read the lesson. | `""` | `lesson_task_ref` |
| `confidence` | number | no | In [0, 1]. The caller's claim; memkernel never computes or checks it. | none: no confidence filter passes it | `lesson_confidence` (a float; no key when not given) |
| `expires_at` | string | no | ISO 8601 with a time zone, converted to UTC. It may lie in the past: the lesson is written already hidden. | none: no explicit expiry | `lesson_expires_at` (ISO 8601, UTC) |
| `evidence` | list of strings | no | Opaque references (traces, contrast reports), stored and returned byte for byte; memkernel never parses, resolves or checks them. | `[]` | `lesson_evidence` (a JSON string) |
| `evidence_schemas` | object of strings to strings | no | The version of each schema the references follow, for example `{"haa-trace": "2"}`. Stored as given, not interpreted. | `{}` | `lesson_evidence_schemas` (a JSON string) |
| `reviewed_by` | string | no | Who reviewed it. The caller's claim; memkernel never checks who the reviewer is. | `""` | `lesson_reviewed_by` |
| `created_at` | string (ISO 8601, UTC) | set by memkernel | Set when the record is first written and never changed. A caller's `created_at` is refused. | none | `lesson_created_at` |

`retain` raises `ValueError`, and writes nothing, for a lesson that breaks a rule above, for a key the table does not
define, for `type="lesson"` without `lesson` or `lesson` with another type, and for a lesson with `checkpoint=true` (a
lesson is never a checkpoint). Only records written as lessons carry these keys, plus the internal `lesson_identity`.

## Identity

`retain` dedups a lesson into a live lesson equal in all four of:
- its content (canonical form);
- its `lesson` object without `created_at` (keys sorted, lists in order);
- its scope;
- the record it supersedes, if any.

A retry is therefore idempotent and keeps the first `created_at`. Any difference makes a new record. An expired lesson
still counts as live for dedup. `lesson_identity` stores the SHA-256 of these four.

## `lesson_filter` (on `recall`)

| Key | Matches |
|---|---|
| `component`, `task_type`, `repo`, `decision`, `applicability` | The field exactly, case included. |
| `min_confidence` | `confidence` at or above it. A lesson without a confidence never passes, even `0`. |

Unknown keys are refused, and so is a `lesson_filter` with a `type` other than `lesson` or with `order="newest"`.

## Versions

memkernel reads every version it lists; today that is only `"1"`. A change that would break records written
under a version gets a new version string, with its own section here and its own reader, and memkernel keeps reading the
old one. A lesson written under a version memkernel does not list is refused rather than having fields dropped or kept
unchecked, so a harness written for a newer schema learns that the memkernel it talks to is older. To add a version:
- add it to `LESSON_SCHEMA_VERSIONS` in `src/memkernel/core/lessons.py`;
- add its rules to `parse_lesson`;
- add its section to this document, as `lesson-v<n>.md`.

Each stored lesson carries the version it was written under (`lesson_schema_version`).
