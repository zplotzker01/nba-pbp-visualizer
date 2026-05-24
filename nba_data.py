"""Data access layer for the NBA play-by-play visualizer.

Wraps `nba_api` endpoints and caches results with Streamlit so the app stays snappy.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Optional

import pandas as pd
import streamlit as st
from nba_api.stats.endpoints import (
    boxscoresummaryv2,
    boxscoretraditionalv2,
    playbyplayv3,
    scoreboardv2,
)
from nba_api.stats.static import teams as static_teams

_REQUEST_TIMEOUT = 30


def _retry(call, attempts: int = 3, delay: float = 1.5):
    """Run `call()` with simple linear-backoff retries.

    stats.nba.com is reliable but occasionally returns transient timeouts/5xx from cloud
    IPs (Streamlit Cloud lives behind AWS). One quick retry catches most of those.
    """
    import time

    last_exc = None
    for i in range(attempts):
        try:
            return call()
        except Exception as exc:  # nba_api wraps everything in its own ConnectionError
            last_exc = exc
            if i == attempts - 1:
                break
            time.sleep(delay * (i + 1))
    raise last_exc  # type: ignore[misc]


def all_teams() -> list[dict]:
    return sorted(static_teams.get_teams(), key=lambda t: t["full_name"])


@st.cache_data(ttl=60 * 60 * 6, show_spinner=False)
def games_on_date(game_date: dt.date) -> pd.DataFrame:
    """Return a DataFrame of games on `game_date` with HOME/VISITOR team metadata."""
    sb = _retry(
        lambda: scoreboardv2.ScoreboardV2(
            game_date=game_date.strftime("%Y-%m-%d"), timeout=_REQUEST_TIMEOUT
        )
    )
    header = sb.game_header.get_data_frame()
    if header.empty:
        return header

    teams_df = pd.DataFrame(all_teams())[["id", "abbreviation", "full_name"]].rename(
        columns={"id": "TEAM_ID"}
    )
    home = teams_df.rename(
        columns={"abbreviation": "HOME_ABBR", "full_name": "HOME_NAME", "TEAM_ID": "HOME_TEAM_ID"}
    )
    away = teams_df.rename(
        columns={"abbreviation": "AWAY_ABBR", "full_name": "AWAY_NAME", "TEAM_ID": "VISITOR_TEAM_ID"}
    )
    out = header.merge(home, on="HOME_TEAM_ID", how="left").merge(
        away, on="VISITOR_TEAM_ID", how="left"
    )
    return out[
        [
            "GAME_ID",
            "GAME_STATUS_TEXT",
            "HOME_TEAM_ID",
            "VISITOR_TEAM_ID",
            "HOME_ABBR",
            "AWAY_ABBR",
            "HOME_NAME",
            "AWAY_NAME",
        ]
    ]


def find_game(game_date: dt.date, team_id: int) -> Optional[dict]:
    """Return a dict describing the game `team_id` played on `game_date`, or None."""
    games = games_on_date(game_date)
    if games.empty:
        return None
    mask = (games["HOME_TEAM_ID"] == team_id) | (games["VISITOR_TEAM_ID"] == team_id)
    matches = games[mask]
    if matches.empty:
        return None
    row = matches.iloc[0]
    return {
        "game_id": row["GAME_ID"],
        "status": row["GAME_STATUS_TEXT"],
        "home_team_id": int(row["HOME_TEAM_ID"]),
        "away_team_id": int(row["VISITOR_TEAM_ID"]),
        "home_abbr": row["HOME_ABBR"],
        "away_abbr": row["AWAY_ABBR"],
        "home_name": row["HOME_NAME"],
        "away_name": row["AWAY_NAME"],
    }


_CLOCK_RE = re.compile(r"PT(\d+)M(\d+(?:\.\d+)?)S")


def _parse_clock_remaining(clock: str) -> float:
    """Convert 'PT05M47.00S' to seconds remaining in the period."""
    if not isinstance(clock, str):
        return 0.0
    m = _CLOCK_RE.match(clock)
    if not m:
        return 0.0
    return int(m.group(1)) * 60 + float(m.group(2))


def _seconds_elapsed(period: int, remaining: float) -> float:
    period_len = 12 * 60 if period <= 4 else 5 * 60
    prior = sum(12 * 60 if p <= 4 else 5 * 60 for p in range(1, period))
    return prior + (period_len - remaining)


@st.cache_data(ttl=60 * 60 * 24, show_spinner=False)
def play_by_play(game_id: str) -> pd.DataFrame:
    """Fetch PBP V3 for `game_id` and add convenience columns.

    Adds:
      - `secondsRemaining`: seconds left in the current period.
      - `secondsElapsed`: total seconds elapsed since tipoff.
      - `scoreHomeFilled`, `scoreAwayFilled`: forward-filled cumulative score.
    """
    pbp = _retry(lambda: playbyplayv3.PlayByPlayV3(game_id=game_id, timeout=_REQUEST_TIMEOUT))
    df = pbp.play_by_play.get_data_frame().copy()

    df["secondsRemaining"] = df["clock"].apply(_parse_clock_remaining)
    df["secondsElapsed"] = df.apply(
        lambda r: _seconds_elapsed(int(r["period"]), r["secondsRemaining"]), axis=1
    )

    # Score columns come in as object/empty strings; coerce and forward-fill so every event
    # carries the running score.
    for col in ("scoreHome", "scoreAway"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["scoreHomeFilled"] = df["scoreHome"].ffill().fillna(0).astype(int)
    df["scoreAwayFilled"] = df["scoreAway"].ffill().fillna(0).astype(int)

    return df


@st.cache_data(ttl=60 * 60 * 24, show_spinner=False)
def box_score_traditional(game_id: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    bs = _retry(
        lambda: boxscoretraditionalv2.BoxScoreTraditionalV2(
            game_id=game_id, timeout=_REQUEST_TIMEOUT
        )
    )
    return bs.player_stats.get_data_frame(), bs.team_stats.get_data_frame()


@st.cache_data(ttl=60 * 60 * 24, show_spinner=False)
def line_score(game_id: str) -> pd.DataFrame:
    """Quarter-by-quarter points for each team."""
    summary = _retry(
        lambda: boxscoresummaryv2.BoxScoreSummaryV2(
            game_id=game_id, timeout=_REQUEST_TIMEOUT
        )
    )
    return summary.line_score.get_data_frame()


def shots_from_pbp(pbp: pd.DataFrame) -> pd.DataFrame:
    """Extract shot attempts (made + missed) from a PBP-V3 frame.

    Coordinates use the standard NBA legacy system: hoop at (0, 0), x in [-250, 250]
    tenths of feet, y growing toward halfcourt.
    """
    shots = pbp[pbp["actionType"].isin(["Made Shot", "Missed Shot"])].copy()
    shots["made"] = shots["actionType"] == "Made Shot"
    shots = shots.rename(columns={"xLegacy": "x", "yLegacy": "y"})
    return shots[
        [
            "period",
            "clock",
            "teamId",
            "teamTricode",
            "personId",
            "playerName",
            "x",
            "y",
            "shotDistance",
            "shotValue",
            "made",
            "subType",
            "description",
        ]
    ]
