"""Half-court diagram for shot charts.

Coordinate system matches `xLegacy`/`yLegacy` from PlayByPlayV3 (and the classic
`LOC_X`/`LOC_Y` from shotchartdetail): hoop at (0, 0), units are tenths of a foot.
x in [-250, 250] (50ft court width), y grows from baseline toward halfcourt.
"""
from __future__ import annotations

import matplotlib.pyplot as plt
from matplotlib.patches import Arc, Circle, Rectangle


def draw_half_court(ax=None, line_color: str = "#333", lw: float = 1.5):
    """Draw a half-court diagram on `ax` (a matplotlib Axes). Returns the Axes."""
    if ax is None:
        _, ax = plt.subplots(figsize=(6, 5.6))

    # Hoop (9" diameter -> 7.5 units radius)
    ax.add_patch(Circle((0, 0), radius=7.5, linewidth=lw, color=line_color, fill=False))
    # Backboard
    ax.add_patch(Rectangle((-30, -7.5), 60, -1, linewidth=lw, color=line_color))
    # Paint (key) — 16ft wide, 19ft from baseline to FT line
    ax.add_patch(Rectangle((-80, -47.5), 160, 190, linewidth=lw, color=line_color, fill=False))
    # Free-throw arc (solid top, dashed bottom)
    ax.add_patch(Arc((0, 142.5), 120, 120, theta1=0, theta2=180, linewidth=lw, color=line_color))
    ax.add_patch(
        Arc((0, 142.5), 120, 120, theta1=180, theta2=360, linewidth=lw, color=line_color,
            linestyle="dashed")
    )
    # Restricted area (4 ft radius)
    ax.add_patch(Arc((0, 0), 80, 80, theta1=0, theta2=180, linewidth=lw, color=line_color))
    # Three-point line: corners are straight up to y=92.5, then arc with 23'9" radius (237.5)
    ax.add_patch(Rectangle((-220, -47.5), 0, 140, linewidth=lw, color=line_color))
    ax.add_patch(Rectangle((220, -47.5), 0, 140, linewidth=lw, color=line_color))
    ax.add_patch(
        Arc((0, 0), 475, 475, theta1=22, theta2=158, linewidth=lw, color=line_color)
    )
    # Half-court line
    ax.add_patch(Rectangle((-250, 422.5), 500, 0, linewidth=lw, color=line_color))
    # Sidelines / baseline
    ax.add_patch(Rectangle((-250, -47.5), 500, 470, linewidth=lw, color=line_color, fill=False))

    ax.set_xlim(-260, 260)
    ax.set_ylim(-60, 430)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    for spine in ax.spines.values():
        spine.set_visible(False)
    return ax
