"""Render the holdout allocation comparison from the aggregate output."""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.ticker import PercentFormatter

out = Path(__file__).resolve().parent / "results"
table = pd.read_csv(out / "allocation_summary.csv")
test = table[table["split"] == "test"]
fig, ax = plt.subplots(figsize=(7.9, 3.7), layout="constrained")
styles = [
    ("training_share", "Training-period share", "#00766D", "o", 8),
    ("recent_4wk_share", "Recent 4-week share", "#335C9B", "s", 6),
    ("equal", "Equal split", "#61666B", "^", 6),
]
for policy, label, color, marker, size in styles:
    rows = test[test.policy == policy].sort_values("supply_ratio")
    ax.plot(rows.supply_ratio, rows.fill_rate, label=label, color=color, marker=marker,
            markersize=size, linewidth=2)
    ax.annotate(f"{rows.fill_rate.iloc[-1]:.1%}", (1, rows.fill_rate.iloc[-1]),
                xytext=(6, 0), textcoords="offset points", va="center", color=color)
ax.set_title("How much recorded demand could each allocation rule fill?", loc="left",
             fontsize=13, fontweight="bold", pad=12)
ax.set_ylabel("Units fulfilled / recorded units")
ax.set_xlabel("Weekly supply as a share of trailing four-week sales")
ax.set_xticks([0.6, 0.8, 1.0])
ax.set_xlim(0.56, 1.08)
ax.set_ylim(0.18, 0.55)
ax.xaxis.set_major_formatter(PercentFormatter(1))
ax.yaxis.set_major_formatter(PercentFormatter(1))
ax.spines[["top", "right"]].set_visible(False)
ax.grid(axis="y", color="#DADEE0", linewidth=0.7)
ax.set_axisbelow(True)
ax.legend(loc="lower right", frameon=False, fontsize=9)
fig.savefig(out / "allocation.png", dpi=160)
