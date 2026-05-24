# NBA Play-by-Play Visualizer

Interactive Streamlit app that pulls NBA play-by-play data for any historical game and visualizes:

- **Score timeline** — running score and lead margin
- **Shot chart** — made/missed shots plotted on a half-court for each team
- **5-man lineup +/-** — every 5-player unit's net points and minutes
- **Quarter & player breakdowns** — line score, stacked bar chart, full box score
- **Play-by-play feed** — filterable by period / team / action type

Powered by [`nba_api`](https://github.com/swar/nba_api).

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Run

```bash
.venv/bin/streamlit run app.py
```

Then pick a date and team in the sidebar.

## Notes

- Game data goes back to the 1996–97 season (the earliest with PBP coverage on stats.nba.com).
- Lineup detection walks the play-by-play, identifying starters per period and replaying every substitution to attribute score deltas to whichever 5-man unit was on the floor.
- The app caches API responses with `st.cache_data` so re-picking the same game is instant.
