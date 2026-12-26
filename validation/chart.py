"""Draw docs/fake_promos.png from the fake-promotion lifts saved by real_data.py."""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

HERE = Path(__file__).parent
INK, MUTED, GREY, BLUE, SURFACE = "#0b0b0b", "#52514e", "#c3c2b7", "#2a78d6", "#fcfcfb"

f = pd.read_csv(HERE / "fake_promos.csv")
lift = f["lift"].clip(-1, 1.0999) * 100
plt.rcParams["font.family"] = ["Inter", "DejaVu Sans"]
fig, ax = plt.subplots(figsize=(10.8, 7.2), dpi=150, facecolor=SURFACE)
ax.set_facecolor(SURFACE)
n, edges = np.histogram(lift, bins=np.arange(-100, 111, 10))
ax.bar(edges[:-1] + 5, n, width=9, color=[BLUE if e >= 20 else GREY for e in edges[:-1]])
share = (f["lift"] >= .20).mean()
ax.axvline(0, color=MUTED, lw=1)
ax.text(1.5, n.max() * 1.05, "Normal sales", color=MUTED, fontsize=12)
ax.text(58, n.max() * .62, f"{share:.0%} looked like\na lift of 20% or more", color=INK, fontsize=17, fontweight="bold", ha="left", linespacing=1.35,
        bbox=dict(facecolor=SURFACE, edgecolor="none", pad=4))
ax.set_ylim(0, n.max() * 1.13)
ax.set_xticks(range(-100, 101, 50), ["−100%", "−50%", "0%", "+50%", "+100%\nor more"])
ax.set_xlabel("Sales compared with the product's normal level", color=MUTED, fontsize=12, labelpad=8)
ax.set_ylabel("Fake promotions", color=MUTED, fontsize=12)
ax.tick_params(colors=MUTED, labelsize=12, length=0)
ax.grid(axis="y", color="#e1e0d9", lw=.8)
ax.set_axisbelow(True)
for s in ax.spines.values():
    s.set_visible(False)
fig.text(.06, .945, f"I tested {len(f)} promotions that never happened", fontsize=23, fontweight="bold", color=INK, va="top")
fig.text(.06, .875, f"Ordinary weeks with no price cut above 5%, {f['product'].nunique()} grocery products, 2017", fontsize=14, color=MUTED, va="top")
fig.text(.06, .025, "Data: The Complete Journey (84.51°), purchases of 2,469 households, CC0", fontsize=10.5, color=MUTED)
fig.subplots_adjust(left=.09, right=.96, top=.80, bottom=.17)
(HERE.parent / "docs").mkdir(exist_ok=True)
fig.savefig(HERE.parent / "docs/fake_promos.png", facecolor=SURFACE)
