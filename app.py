"""NBA play-by-play visualizer.

Run with:
    streamlit run app.py
"""
from __future__ import annotations

import datetime as dt

import altair as alt
import matplotlib.pyplot as plt
import pandas as pd
import streamlit as st

import nba_data as data
import lineup as lineup_mod
from court import draw_half_court

st.set_page_config(page_title="NBA Play-by-Play Visualizer", layout="wide")

# -----------------------------------------------------------------------------
# Sidebar — game picker
# -----------------------------------------------------------------------------
st.sidebar.header("Pick a game")

today = dt.date.today()
default_date = dt.date(2024, 12, 25)  # NBA Christmas Day slate — reliable demo data.
game_date = st.sidebar.date_input(
    "Game date",
    value=default_date,
    min_value=dt.date(1996, 11, 1),
    max_value=today,
)

teams = data.all_teams()
team_options = {f"{t['full_name']} ({t['abbreviation']})": t["id"] for t in teams}
team_label = st.sidebar.selectbox(
    "Team",
    options=list(team_options.keys()),
    index=list(team_options.keys()).index("Golden State Warriors (GSW)")
    if "Golden State Warriors (GSW)" in team_options
    else 0,
)
team_id = team_options[team_label]

with st.spinner("Looking up game..."):
    game = data.find_game(game_date, team_id)

if not game:
    st.title("NBA Play-by-Play Visualizer")
    st.warning(
        f"No game found for **{team_label}** on **{game_date.strftime('%b %d, %Y')}**.\n\n"
        "Try a different date or team. Use the sidebar to change selection."
    )
    st.stop()

# -----------------------------------------------------------------------------
# Header
# -----------------------------------------------------------------------------
st.title(f"{game['away_name']} @ {game['home_name']}")
st.caption(f"{game_date.strftime('%A, %B %d, %Y')} · Game ID `{game['game_id']}` · {game['status']}")

with st.spinner("Loading play-by-play..."):
    pbp = data.play_by_play(game["game_id"])
    players_box, team_box = data.box_score_traditional(game["game_id"])
    lines = data.line_score(game["game_id"])

if pbp.empty:
    st.error("No play-by-play data available for this game.")
    st.stop()

final_home = int(pbp.iloc[-1]["scoreHomeFilled"])
final_away = int(pbp.iloc[-1]["scoreAwayFilled"])

score_cols = st.columns([1, 1, 2])
score_cols[0].metric(f"{game['away_abbr']}", final_away)
score_cols[1].metric(f"{game['home_abbr']}", final_home)
score_cols[2].markdown(
    f"### **{game['away_abbr']} {final_away} — {final_home} {game['home_abbr']}**\n"
    + ("🏆 " + game["away_abbr"] if final_away > final_home else "🏆 " + game["home_abbr"])
)

# Map team_id to abbreviations for downstream tabs.
team_abbr = {
    game["home_team_id"]: game["home_abbr"],
    game["away_team_id"]: game["away_abbr"],
}
team_color = {
    game["home_team_id"]: "#1f77b4",
    game["away_team_id"]: "#d62728",
}

# -----------------------------------------------------------------------------
# Tabs
# -----------------------------------------------------------------------------
tab_timeline, tab_shots, tab_lineups, tab_breakdown, tab_feed = st.tabs(
    ["📈 Score timeline", "🎯 Shot chart", "👥 Lineup +/-", "📊 Breakdowns", "📝 Play-by-play feed"]
)

# -----------------------------------------------------------------------------
# Score timeline
# -----------------------------------------------------------------------------
with tab_timeline:
    st.subheader("Score progression")
    ts = pbp[["secondsElapsed", "scoreHomeFilled", "scoreAwayFilled", "period"]].rename(
        columns={
            "secondsElapsed": "Game seconds",
            "scoreHomeFilled": game["home_abbr"],
            "scoreAwayFilled": game["away_abbr"],
        }
    )
    melted = ts.melt(
        id_vars=["Game seconds", "period"], var_name="Team", value_name="Score"
    )
    line = (
        alt.Chart(melted)
        .mark_line(interpolate="step-after")
        .encode(
            x=alt.X("Game seconds:Q", title="Game time (seconds)"),
            y=alt.Y("Score:Q"),
            color=alt.Color(
                "Team:N",
                scale=alt.Scale(
                    domain=[game["home_abbr"], game["away_abbr"]],
                    range=[team_color[game["home_team_id"]], team_color[game["away_team_id"]]],
                ),
            ),
            tooltip=["Team", "Score", "Game seconds", "period"],
        )
        .properties(height=380)
    )
    # Vertical lines at period boundaries.
    boundaries = pd.DataFrame(
        {"x": [12 * 60 * i for i in range(1, 5)] + [12 * 60 * 4 + 5 * 60 * i for i in range(1, 6)]}
    )
    rules = alt.Chart(boundaries).mark_rule(strokeDash=[4, 4], color="#888").encode(x="x:Q")
    st.altair_chart(line + rules, use_container_width=True)

    # Lead chart
    st.subheader("Lead margin (home − away)")
    margin_df = pbp[["secondsElapsed"]].copy()
    margin_df["Margin"] = pbp["scoreHomeFilled"] - pbp["scoreAwayFilled"]
    margin_df["Leader"] = margin_df["Margin"].apply(
        lambda m: game["home_abbr"] if m > 0 else (game["away_abbr"] if m < 0 else "Tied")
    )
    margin_chart = (
        alt.Chart(margin_df)
        .mark_area(interpolate="step-after", opacity=0.6)
        .encode(
            x=alt.X("secondsElapsed:Q", title="Game time (seconds)"),
            y=alt.Y(
                "Margin:Q",
                title=f"{game['home_abbr']} lead (+) / {game['away_abbr']} lead (−)",
            ),
            color=alt.condition(
                "datum.Margin >= 0",
                alt.value(team_color[game["home_team_id"]]),
                alt.value(team_color[game["away_team_id"]]),
            ),
            tooltip=["Margin", "secondsElapsed", "Leader"],
        )
        .properties(height=240)
    )
    st.altair_chart(margin_chart + rules, use_container_width=True)

# -----------------------------------------------------------------------------
# Shot chart
# -----------------------------------------------------------------------------
with tab_shots:
    st.subheader("Shot locations")
    shots = data.shots_from_pbp(pbp)
    if shots.empty:
        st.info("No shot data for this game.")
    else:
        col1, col2 = st.columns(2)
        for col, tid in ((col1, game["away_team_id"]), (col2, game["home_team_id"])):
            abbr = team_abbr[tid]
            team_shots = shots[shots["teamId"] == tid]
            made = int(team_shots["made"].sum())
            attempted = len(team_shots)
            pct = (made / attempted * 100) if attempted else 0
            with col:
                st.markdown(f"**{abbr}** — {made}/{attempted} FG ({pct:.1f}%)")
                fig, ax = plt.subplots(figsize=(5, 4.7))
                draw_half_court(ax)
                made_df = team_shots[team_shots["made"]]
                miss_df = team_shots[~team_shots["made"]]
                ax.scatter(miss_df["x"], miss_df["y"], marker="x", s=40,
                           color="#d62728", alpha=0.65, linewidths=1.2, label=f"Miss ({len(miss_df)})")
                ax.scatter(made_df["x"], made_df["y"], marker="o", s=42,
                           color="#2ca02c", alpha=0.8, edgecolors="white", linewidths=0.5,
                           label=f"Make ({len(made_df)})")
                ax.legend(loc="upper right", fontsize=8, frameon=True)
                fig.tight_layout()
                st.pyplot(fig, clear_figure=True)

        # Top shooters table
        st.markdown("#### Top scorers from the field")
        scorer = (
            shots.assign(pts=lambda s: s["made"] * s["shotValue"])
            .groupby(["teamId", "playerName"], as_index=False)
            .agg(FGM=("made", "sum"), FGA=("made", "size"), PTS=("pts", "sum"))
        )
        scorer["Team"] = scorer["teamId"].map(team_abbr)
        scorer["FG%"] = (scorer["FGM"] / scorer["FGA"] * 100).round(1)
        st.dataframe(
            scorer[["Team", "playerName", "FGM", "FGA", "FG%", "PTS"]]
            .rename(columns={"playerName": "Player"})
            .sort_values("PTS", ascending=False)
            .reset_index(drop=True),
            use_container_width=True,
            hide_index=True,
        )

# -----------------------------------------------------------------------------
# Lineup +/-
# -----------------------------------------------------------------------------
with tab_lineups:
    st.subheader("5-man lineup plus/minus")
    st.caption(
        "How each 5-player unit performed while sharing the floor. Derived from substitutions in "
        "the play-by-play; offensive/defensive points come from scoring events inside each stint."
    )

    with st.spinner("Computing lineups..."):
        stints = lineup_mod.compute_lineup_stints(
            pbp, players_box, game["home_team_id"], game["away_team_id"]
        )
    player_names = dict(zip(players_box["PLAYER_ID"].astype(int), players_box["PLAYER_NAME"]))

    min_minutes = st.slider(
        "Minimum minutes on floor", min_value=0.0, max_value=15.0, value=1.0, step=0.5
    )

    for tid in (game["home_team_id"], game["away_team_id"]):
        abbr = team_abbr[tid]
        agg = lineup_mod.aggregate_by_lineup(stints, tid, player_names)
        if agg.empty:
            st.info(f"No lineup data for {abbr}.")
            continue
        agg = agg[agg["minutes"] >= min_minutes]
        st.markdown(f"### {abbr}")
        st.dataframe(
            agg[["lineup", "minutes", "team_points", "opp_points", "plus_minus", "stints"]]
            .rename(
                columns={
                    "lineup": "Lineup",
                    "minutes": "Min",
                    "team_points": f"{abbr} PTS",
                    "opp_points": "OPP PTS",
                    "plus_minus": "+/-",
                    "stints": "Stints",
                }
            )
            .reset_index(drop=True),
            use_container_width=True,
            hide_index=True,
            column_config={
                "+/-": st.column_config.NumberColumn(format="%+d"),
                "Min": st.column_config.NumberColumn(format="%.2f"),
            },
        )

# -----------------------------------------------------------------------------
# Breakdowns
# -----------------------------------------------------------------------------
with tab_breakdown:
    st.subheader("By quarter")
    if not lines.empty:
        quarter_cols = [c for c in lines.columns if c.startswith("PTS_QTR")]
        ot_cols = [c for c in lines.columns if c.startswith("PTS_OT") and lines[c].sum() > 0]
        keep = ["TEAM_ABBREVIATION"] + quarter_cols + ot_cols + ["PTS"]
        ls = lines[keep].rename(
            columns={
                **{c: c.replace("PTS_QTR", "Q") for c in quarter_cols},
                **{c: c.replace("PTS_", "") for c in ot_cols},
                "TEAM_ABBREVIATION": "Team",
                "PTS": "Total",
            }
        )
        st.dataframe(ls, hide_index=True, use_container_width=True)

        # Stacked bar of quarter points
        long = ls.melt(
            id_vars="Team",
            value_vars=[c for c in ls.columns if c not in ("Team", "Total")],
            var_name="Period",
            value_name="Points",
        )
        bar = (
            alt.Chart(long)
            .mark_bar()
            .encode(
                x=alt.X("Period:N", sort=None),
                y="Points:Q",
                color=alt.Color(
                    "Team:N",
                    scale=alt.Scale(
                        domain=[game["home_abbr"], game["away_abbr"]],
                        range=[team_color[game["home_team_id"]], team_color[game["away_team_id"]]],
                    ),
                ),
                xOffset="Team:N",
                tooltip=["Team", "Period", "Points"],
            )
            .properties(height=300)
        )
        st.altair_chart(bar, use_container_width=True)

    st.subheader("Player box score")
    box = players_box[
        ["TEAM_ABBREVIATION", "PLAYER_NAME", "MIN", "PTS", "REB", "AST", "STL", "BLK", "TO",
         "FGM", "FGA", "FG3M", "FG3A", "FTM", "FTA", "PLUS_MINUS"]
    ].rename(columns={"TEAM_ABBREVIATION": "Team", "PLAYER_NAME": "Player"})
    box = box[box["MIN"].notna() & (box["MIN"] != "")]
    st.dataframe(
        box.sort_values(["Team", "PTS"], ascending=[True, False]),
        hide_index=True,
        use_container_width=True,
        column_config={
            "PLUS_MINUS": st.column_config.NumberColumn(format="%+d"),
        },
    )

# -----------------------------------------------------------------------------
# Play-by-play feed
# -----------------------------------------------------------------------------
with tab_feed:
    st.subheader("Filterable feed")

    colA, colB, colC = st.columns(3)
    selected_period = colA.multiselect(
        "Period", options=sorted(pbp["period"].unique()), default=sorted(pbp["period"].unique())
    )
    team_filter = colB.multiselect(
        "Team",
        options=[game["away_abbr"], game["home_abbr"]],
        default=[game["away_abbr"], game["home_abbr"]],
    )
    action_filter = colC.multiselect(
        "Action type",
        options=sorted(a for a in pbp["actionType"].unique() if a),
        default=[],
        help="Leave blank to show all action types.",
    )

    filtered = pbp[pbp["period"].isin(selected_period)].copy()
    abbrs_selected = set(team_filter)
    if abbrs_selected != {game["away_abbr"], game["home_abbr"]}:
        filtered = filtered[
            filtered["teamTricode"].isin(abbrs_selected) | (filtered["teamTricode"] == "")
        ]
    if action_filter:
        filtered = filtered[filtered["actionType"].isin(action_filter)]

    # Display columns
    display = filtered[
        ["period", "clock", "teamTricode", "scoreAwayFilled", "scoreHomeFilled", "description"]
    ].rename(
        columns={
            "period": "Q",
            "clock": "Time",
            "teamTricode": "Team",
            "scoreAwayFilled": game["away_abbr"],
            "scoreHomeFilled": game["home_abbr"],
            "description": "Play",
        }
    )
    # Pretty time (PT11M48.00S -> 11:48)
    import re as _re

    def _pretty(c):
        m = _re.match(r"PT(\d+)M(\d+)(?:\.\d+)?S", c or "")
        if m:
            return f"{int(m.group(1)):d}:{int(m.group(2)):02d}"
        return c

    display["Time"] = display["Time"].apply(_pretty)
    st.dataframe(display.reset_index(drop=True), hide_index=True, use_container_width=True, height=600)
