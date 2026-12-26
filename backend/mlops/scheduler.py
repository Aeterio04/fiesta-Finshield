"""2-simulated-day expanding-window outer MLOps scheduler (PRD 4.4 & 11.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping, Optional

import yaml


def parse_utc(ts: str | datetime) -> datetime:
    """Parse ISO-8601 UTC timestamp string or normalize datetime to UTC."""
    if isinstance(ts, datetime):
        return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)
    cleaned = ts.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    dt = datetime.fromisoformat(cleaned)
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def in_half_open_window(ts: str | datetime, start: datetime, end: datetime) -> bool:
    """Return True iff start <= ts < end (half-open interval)."""
    dt = parse_utc(ts)
    return start <= dt < end


@dataclass(frozen=True)
class ScheduledCycle:
    """Immutable schedule specification for one outer MLOps refresh cycle."""

    cycle_id: int
    train_start: datetime
    train_end: datetime
    eval_start: datetime
    eval_end: datetime
    data_cutoff: datetime
    label_availability_cutoff: datetime
    label_delay_hours: int
    label_delay_assumption: str
    formal_promotion_eval: bool
    replay_buffer_enabled: bool
    replay_buffer_fraction: float


class MLOpsScheduler:
    """Schedules Cycles 1-3 expanding-window runs with strict test/tail isolation."""

    # Hard ceiling: test window starts 2022-09-09T00:00:00Z; tail starts 2022-09-11T00:00:00Z.
    TEST_WINDOW_START = datetime(2022, 9, 9, 0, 0, 0, tzinfo=timezone.utc)
    TAIL_AUDIT_START = datetime(2022, 9, 11, 0, 0, 0, tzinfo=timezone.utc)

    def __init__(
        self,
        schedule_config: Optional[Mapping[str, Any]] = None,
        config_path: Path | str = "configs/mlops_schedule.yaml",
        label_delay_hours: int = 0,
    ) -> None:
        if label_delay_hours < 0:
            raise ValueError("label_delay_hours cannot be negative")
        if schedule_config is None:
            raw = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))
        else:
            raw = dict(schedule_config)

        outer = raw.get("outer_cadence")
        if not isinstance(outer, Mapping) or not outer.get("cycles"):
            raise ValueError("Missing outer_cadence.cycles in schedule config")

        self._label_delay_hours = int(label_delay_hours)
        self._replay_enabled = bool(outer.get("replay_buffer_enabled", True))
        self._replay_fraction = float(outer.get("replay_buffer_fraction", 0.20))
        self._cycles: list[ScheduledCycle] = []

        for entry in outer["cycles"]:
            t_start = parse_utc(entry["train_window"][0])
            t_end = parse_utc(entry["train_window"][1])
            e_start = parse_utc(entry["eval_window"][0])
            e_end = parse_utc(entry["eval_window"][1])

            if not (t_start < t_end <= e_start < e_end):
                raise ValueError(f"Invalid chronological ordering in cycle {entry['cycle_id']}")
            if t_end > self.TEST_WINDOW_START or e_end > self.TEST_WINDOW_START:
                raise ValueError(
                    f"Cycle {entry['cycle_id']} encroaches on untouched test (9-10 Sep) or tail (11-18 Sep)"
                )

            data_cutoff = t_end
            label_cutoff = data_cutoff - timedelta(hours=self._label_delay_hours)
            if self._label_delay_hours == 0:
                assumption = (
                    "Immediate label availability assumed (label_delay_hours=0): "
                    "all HI-Small labels strictly before data_cutoff are eligible."
                )
            else:
                assumption = (
                    f"Simulated label-maturity delay of {self._label_delay_hours}h: "
                    f"only labels before {label_cutoff.isoformat()} enter training."
                )

            self._cycles.append(
                ScheduledCycle(
                    cycle_id=int(entry["cycle_id"]),
                    train_start=t_start,
                    train_end=t_end,
                    eval_start=e_start,
                    eval_end=e_end,
                    data_cutoff=data_cutoff,
                    label_availability_cutoff=label_cutoff,
                    label_delay_hours=self._label_delay_hours,
                    label_delay_assumption=assumption,
                    formal_promotion_eval=bool(entry.get("formal_promotion_eval", False)),
                    replay_buffer_enabled=self._replay_enabled,
                    replay_buffer_fraction=self._replay_fraction,
                )
            )

    def get_cycles(self) -> list[ScheduledCycle]:
        return list(self._cycles)

    def get_cycle(self, cycle_id: int) -> ScheduledCycle:
        for cycle in self._cycles:
            if cycle.cycle_id == cycle_id:
                return cycle
        raise KeyError(f"Unknown outer cycle_id: {cycle_id}")

    def filter_eligible_timestamps(
        self,
        cycle: ScheduledCycle,
        timestamps: list[datetime | str],
    ) -> list[int]:
        """Return indices of records eligible for training under half-open [train_start, label_availability_cutoff)."""
        indices: list[int] = []
        for idx, ts in enumerate(timestamps):
            dt = parse_utc(ts)
            if dt >= self.TEST_WINDOW_START:
                raise ValueError(f"Test or tail timestamp leaked into training eligibility check: {dt.isoformat()}")
            if in_half_open_window(dt, cycle.train_start, cycle.label_availability_cutoff):
                indices.append(idx)
        return indices
