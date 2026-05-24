"""Lineup tracking + plus/minus from PlayByPlayV3 events.

Approach:
  1. Build a roster name->id map per team from the box score.
  2. For each period, detect the five starters by walking events in order and
     marking any player whose first appearance is NOT as a sub-in.
  3. Replay events, updating the on-court 5-man unit on each substitution and
     attributing score deltas to whichever 5-man unit is on the floor.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Optional

import pandas as pd

SUB_RE = re.compile(r"SUB:\s*(?P<incoming>.+?)\s+FOR\s+(?P<outgoing>.+)$")


def _norm(s: str) -> str:
    """Lowercase + strip diacritics — 'Schröder' and 'Schroder' both -> 'schroder'."""
    if not s:
        return ""
    nfkd = unicodedata.normalize("NFKD", s)
    no_accents = "".join(c for c in nfkd if not unicodedata.combining(c))
    return no_accents.lower().strip()


@dataclass
class RosterEntry:
    person_id: int
    name: str  # surname-style ("James", "L. James" — whatever PBP uses)
    team_id: int


def build_name_index(pbp: pd.DataFrame, players_box: pd.DataFrame) -> dict[tuple[int, str], int]:
    """Map (team_id, lowercased surname) -> person_id.

    Combines (teamId, playerName) pairs from PBP with the box score (which is more
    complete — even players who never had a PBP action are listed).
    """
    idx: dict[tuple[int, str], int] = {}

    pbp_pairs = pbp[(pbp["personId"] > 0)][["teamId", "personId", "playerName"]].drop_duplicates()
    for _, r in pbp_pairs.iterrows():
        if r["playerName"]:
            idx[(int(r["teamId"]), _norm(str(r["playerName"])))] = int(r["personId"])

    # Box score gives PLAYER_NAME ("First Last") for everyone — include their last name too.
    for _, r in players_box.iterrows():
        team_id = int(r["TEAM_ID"])
        name = str(r.get("PLAYER_NAME", "") or "")
        last = name.split()[-1] if name else ""
        if last:
            key = (team_id, _norm(last))
            idx.setdefault(key, int(r["PLAYER_ID"]))

    return idx


def _resolve_player(name: str, team_id: int, name_idx: dict[tuple[int, str], int]) -> Optional[int]:
    """Best-effort name -> personId resolution for sub events.

    PBP sub descriptions use surnames or initial-form ('L. James'). Names are matched
    with accent-stripped, lower-cased keys so 'Schroder' resolves to 'Schröder'.
    """
    if not name:
        return None
    candidates = [name]
    parts = [p for p in re.split(r"\s+", name) if p and not p.endswith(".")]
    if parts:
        candidates.append(parts[-1])
    for c in candidates:
        pid = name_idx.get((team_id, _norm(c)))
        if pid:
            return pid
    # Fall back: surname suffix match on this team.
    target = _norm(parts[-1] if parts else name)
    for (tid, key), pid in name_idx.items():
        if tid == team_id and key.endswith(target):
            return pid
    return None


def _parse_sub(description: str) -> tuple[Optional[str], Optional[str]]:
    if not isinstance(description, str):
        return None, None
    m = SUB_RE.search(description)
    if not m:
        return None, None
    return m.group("incoming").strip(), m.group("outgoing").strip()


def _starters_for_period(
    period_events: pd.DataFrame,
    team_ids: tuple[int, int],
    name_idx: dict[tuple[int, str], int],
) -> dict[int, set[int]]:
    """Identify the five on-court players for each team at the start of `period`."""
    starters: dict[int, set[int]] = {tid: set() for tid in team_ids}
    subbed_in: dict[int, set[int]] = {tid: set() for tid in team_ids}

    for _, ev in period_events.iterrows():
        team_id = int(ev["teamId"]) if pd.notna(ev["teamId"]) and ev["teamId"] else 0
        atype = ev["actionType"]

        if atype == "Substitution":
            incoming_name, _ = _parse_sub(ev["description"])
            outgoing_id = int(ev["personId"]) if ev["personId"] else 0
            if team_id in starters:
                # Outgoing player must have been on the floor to be subbed out.
                # If they hadn't been subbed in this period, they started it.
                if outgoing_id and outgoing_id not in subbed_in[team_id]:
                    starters[team_id].add(outgoing_id)
                incoming_id = _resolve_player(incoming_name or "", team_id, name_idx)
                if incoming_id:
                    subbed_in[team_id].add(incoming_id)
        else:
            pid = int(ev["personId"]) if ev["personId"] else 0
            if pid and team_id in starters and pid not in subbed_in[team_id]:
                starters[team_id].add(pid)

    return starters


@dataclass
class LineupStint:
    team_id: int
    players: tuple[int, ...]  # sorted tuple of 5 player IDs
    start_elapsed: float
    end_elapsed: float
    team_points: int
    opp_points: int

    @property
    def seconds(self) -> float:
        return max(0.0, self.end_elapsed - self.start_elapsed)

    @property
    def plus_minus(self) -> int:
        return self.team_points - self.opp_points


def compute_lineup_stints(
    pbp: pd.DataFrame,
    players_box: pd.DataFrame,
    home_team_id: int,
    away_team_id: int,
) -> list[LineupStint]:
    """Walk the PBP and emit a stint each time either team's lineup changes."""
    name_idx = build_name_index(pbp, players_box)
    team_ids = (home_team_id, away_team_id)

    # Sort by (period, descending remaining) using actionNumber as a stable tiebreak.
    pbp = pbp.sort_values(["period", "actionNumber"]).reset_index(drop=True)

    stints: list[LineupStint] = []
    current_lineup: dict[int, set[int]] = {tid: set() for tid in team_ids}
    stint_start_elapsed = 0.0
    stint_start_score = {home_team_id: 0, away_team_id: 0}

    def emit_stint(end_elapsed: float, end_score_home: int, end_score_away: int) -> None:
        nonlocal stint_start_elapsed, stint_start_score
        # Skip emitting empty/degenerate stints (e.g. before the first period starts).
        for tid in team_ids:
            if len(current_lineup[tid]) != 5:
                stint_start_elapsed = end_elapsed
                stint_start_score = {home_team_id: end_score_home, away_team_id: end_score_away}
                return
        end_score = {home_team_id: end_score_home, away_team_id: end_score_away}
        for tid in team_ids:
            opp = away_team_id if tid == home_team_id else home_team_id
            stints.append(
                LineupStint(
                    team_id=tid,
                    players=tuple(sorted(current_lineup[tid])),
                    start_elapsed=stint_start_elapsed,
                    end_elapsed=end_elapsed,
                    team_points=end_score[tid] - stint_start_score[tid],
                    opp_points=end_score[opp] - stint_start_score[opp],
                )
            )
        stint_start_elapsed = end_elapsed
        stint_start_score = {home_team_id: end_score_home, away_team_id: end_score_away}

    last_period = 0
    for _, ev in pbp.iterrows():
        period = int(ev["period"])

        # Period rollover -> reset to starters of new period.
        if period != last_period:
            if last_period > 0:
                # Close out previous period at its current state.
                emit_stint(
                    end_elapsed=ev["secondsElapsed"],
                    end_score_home=int(ev["scoreHomeFilled"]),
                    end_score_away=int(ev["scoreAwayFilled"]),
                )
            period_events = pbp[pbp["period"] == period]
            starters = _starters_for_period(period_events, team_ids, name_idx)
            current_lineup = {tid: set(starters[tid]) for tid in team_ids}
            stint_start_elapsed = ev["secondsElapsed"]
            stint_start_score = {
                home_team_id: int(ev["scoreHomeFilled"]),
                away_team_id: int(ev["scoreAwayFilled"]),
            }
            last_period = period

        if ev["actionType"] == "Substitution":
            team_id = int(ev["teamId"]) if ev["teamId"] else 0
            if team_id not in current_lineup:
                continue
            outgoing_id = int(ev["personId"]) if ev["personId"] else 0
            incoming_name, _ = _parse_sub(ev["description"])
            incoming_id = _resolve_player(incoming_name or "", team_id, name_idx)
            # Emit a stint up to this substitution, then apply the swap.
            emit_stint(
                end_elapsed=ev["secondsElapsed"],
                end_score_home=int(ev["scoreHomeFilled"]),
                end_score_away=int(ev["scoreAwayFilled"]),
            )
            if outgoing_id:
                current_lineup[team_id].discard(outgoing_id)
            if incoming_id:
                current_lineup[team_id].add(incoming_id)

    # Flush final stint at end of game.
    if not pbp.empty:
        last = pbp.iloc[-1]
        emit_stint(
            end_elapsed=last["secondsElapsed"],
            end_score_home=int(last["scoreHomeFilled"]),
            end_score_away=int(last["scoreAwayFilled"]),
        )

    return stints


def aggregate_by_lineup(
    stints: list[LineupStint],
    team_id: int,
    player_names: dict[int, str],
) -> pd.DataFrame:
    """Group stints by 5-player tuple for `team_id` and roll up totals."""
    rows = []
    for s in stints:
        if s.team_id != team_id:
            continue
        rows.append(
            {
                "players": s.players,
                "seconds": s.seconds,
                "team_points": s.team_points,
                "opp_points": s.opp_points,
                "plus_minus": s.plus_minus,
            }
        )
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    grouped = (
        df.groupby("players")
        .agg(
            seconds=("seconds", "sum"),
            team_points=("team_points", "sum"),
            opp_points=("opp_points", "sum"),
            plus_minus=("plus_minus", "sum"),
            stints=("seconds", "size"),
        )
        .reset_index()
    )
    grouped["minutes"] = (grouped["seconds"] / 60).round(2)
    grouped["lineup"] = grouped["players"].apply(
        lambda ps: ", ".join(player_names.get(p, str(p)) for p in ps)
    )
    return grouped.sort_values("seconds", ascending=False)
