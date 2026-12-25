"""Persist validated weekly phase profiles without changing legacy baseload files."""

import hashlib
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pandas as pd
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from dao.prog.config.models.phase import PHASES, Phase
from dao.prog.phase_baseload import build_weekly_phase_profile
from dao.prog.phase_history_plan import PhaseHistoryPlan, read_phase_residual

Count = Annotated[int, Field(strict=True, ge=0)]
PositiveCount = Annotated[int, Field(strict=True, ge=1)]
Energy = Annotated[float, Field(strict=True, allow_inf_nan=False)]


def plan_signature(plan: PhaseHistoryPlan) -> str:
    """Fingerprint only inputs relevant to the historical correction boundary."""
    corrections = {}
    for key, correction in plan.corrections.items():
        corrections[key] = {
            "measurement": correction.measurement.model_dump(mode="json"),
            "flow": correction.flow,
            "connection": (correction.connection.model_dump(mode="json")
                           if correction.connection is not None else None),
            "phase_mapping": (list(correction.charger.phase_mapping)
                              if correction.charger is not None else None),
        }
    data = {"grid": plan.grid.model_dump(mode="json"), "corrections": corrections,
            "measurement_policy": "short-term-coverage-v1"}
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


class PhaseProfileSnapshot(BaseModel):
    """Rows are ordered Monday 00:00 through Sunday 23:00, in local time."""

    version: Literal[1]
    signature: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    time_zone: str
    start: AwareDatetime
    end: AwareDatetime
    min_days: PositiveCount
    phases: tuple[Phase, ...]
    energy_kwh: tuple[tuple[Energy | None, ...], ...]
    sample_days: tuple[Count, ...]
    possible_days: tuple[Count, ...]
    model_config = ConfigDict(extra="forbid", frozen=True)

    @model_validator(mode="after")
    def validate_profile(self):
        try:
            ZoneInfo(self.time_zone)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError("Invalid profile time zone") from exc
        start, end = pd.Timestamp(self.start), pd.Timestamp(self.end)
        if (start >= end or start != start.tz_convert("UTC").floor("h")
                or end != end.tz_convert("UTC").floor("h")):
            raise ValueError("Profile range must contain complete UTC hours")
        if not self.phases or self.phases != tuple(p for p in PHASES if p in self.phases):
            raise ValueError("Invalid profile phases")
        if not (len(self.energy_kwh) == len(self.sample_days) == len(self.possible_days) == 168):
            raise ValueError("Expected 168 weekly profile rows")
        if sum(self.possible_days) > (end - start).total_seconds() / 3600:
            raise ValueError("Profile counts exceed historical range")
        for row, count, possible in zip(self.energy_kwh, self.sample_days, self.possible_days, strict=True):
            if len(row) != len(self.phases) or count > possible:
                raise ValueError("Invalid profile row or coverage counts")
            if count >= self.min_days:
                if any(value is None for value in row):
                    raise ValueError("Missing energy with sufficient samples")
            elif any(value is not None for value in row):
                raise ValueError("Energy with insufficient samples")
        return self


def calculate_profile_snapshot(db_ha, plan, start: datetime, end: datetime,
                               time_zone: str, *, min_days: int) -> PhaseProfileSnapshot:
    """Read historical data once, then construct the versioned profile."""
    residual = read_phase_residual(db_ha, plan, start, end)
    profile = build_weekly_phase_profile(residual, time_zone, min_days=min_days)
    energy = tuple(tuple(None if pd.isna(value) else float(value) for value in row)
                   for row in profile.energy_kwh.itertuples(index=False, name=None))
    return PhaseProfileSnapshot(
        version=1, signature=plan_signature(plan), time_zone=time_zone, start=start, end=end,
        min_days=min_days, phases=tuple(profile.energy_kwh.columns), energy_kwh=energy,
        sample_days=tuple(int(n) for n in profile.sample_days),
        possible_days=tuple(int(n) for n in profile.possible_days),
    )


def save_phase_profile(path: Path, snapshot: PhaseProfileSnapshot) -> None:
    """Atomically replace a complete profile; leave the old file on failure."""
    path = Path(path)
    payload = json.dumps(snapshot.model_dump(mode="json"), allow_nan=False, indent=2) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=f".{path.name}.", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def load_phase_profile(path: Path, plan: PhaseHistoryPlan, time_zone: str,
                       *, min_days: int) -> PhaseProfileSnapshot:
    """Reject corrupt or incompatible profiles; age and horizon checks follow later."""
    snapshot = PhaseProfileSnapshot.model_validate_json(Path(path).read_text(encoding="utf-8"))
    if (snapshot.signature != plan_signature(plan) or snapshot.phases != plan.phases
            or snapshot.time_zone != time_zone or snapshot.min_days != min_days):
        raise ValueError("Historical phase profile does not match current measurement plan")
    return snapshot
