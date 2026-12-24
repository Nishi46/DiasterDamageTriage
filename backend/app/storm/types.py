"""Result types shared by `StormRepository` (which fills them) and `checks` (which judges
them). Pure: no database imports, so `checks.py` stays pure too."""

import uuid
from dataclasses import dataclass, field


@dataclass(frozen=True)
class LostReport:
    """A storm report without exactly one `done` job and exactly one active link."""

    report_id: uuid.UUID
    client_submission_id: str
    done_jobs: int
    active_links: int
    job_statuses: tuple[str, ...] = ()


@dataclass(frozen=True)
class DuplicateFindings:
    """The three ways a report can be duplicated. Empty tuples mean none."""

    dedupe_keys_with_many_jobs: tuple[str, ...] = ()
    reports_with_many_links: tuple[uuid.UUID, ...] = ()
    # Counted by `evidence->>'report_id'` on create/merge events (R14); an absorbed
    # incident's `moved_report_ids` never counts.
    reports_with_many_placements: tuple[uuid.UUID, ...] = ()

    @property
    def empty(self) -> bool:
        return not (
            self.dedupe_keys_with_many_jobs
            or self.reports_with_many_links
            or self.reports_with_many_placements
        )


@dataclass(frozen=True)
class FailedJob:
    """A storm job with `status = failed`; `content_hash` comes from its report."""

    report_id: uuid.UUID | None
    content_hash: str | None
    error: str | None


@dataclass(frozen=True)
class StormRepoResults:
    """Everything the checks need from the database, for one run's `sim:<run_id>:` prefix."""

    stored_report_ids: frozenset[uuid.UUID]
    lost: tuple[LostReport, ...] = ()
    duplicates: DuplicateFindings = field(default_factory=DuplicateFindings)
    failed: tuple[FailedJob, ...] = ()

    @property
    def stored_count(self) -> int:
        return len(self.stored_report_ids)


@dataclass(frozen=True)
class Rejection:
    """A send that never got a 2xx: `status` is None when every retry hit a connection error."""

    client_submission_id: str
    status: int | None
    detail: str


@dataclass(frozen=True)
class SubmitTally:
    """What the submitter saw from the client side of the storm."""

    planned: int  # first sends in the plan
    accepted: dict[str, uuid.UUID] = field(default_factory=dict)  # ID -> report_id (201 or 200)
    rejections: tuple[Rejection, ...] = ()
    status_counts: dict[int, int] = field(default_factory=dict)
    # An ID answered 201 twice created two rows; an ID answered with two report IDs is split.
    created_twice: tuple[str, ...] = ()
    conflicting_ids: tuple[str, ...] = ()
    resubmits_sent: int = 0
    connection_retries: int = 0
    first_sent_at_s: tuple[float, ...] = ()  # real seconds after the start, per first send

    @property
    def accepted_report_ids(self) -> frozenset[uuid.UUID]:
        return frozenset(self.accepted.values())
