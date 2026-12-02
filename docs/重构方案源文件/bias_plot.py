"""Draw figs/bias.svg from the saved simulation results (figs/bias_traj.npz, figs/bias.json) written by bias.py."""
import json
import math
from pathlib import Path

import numpy as np
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

OUT = Path(__file__).parent / "figs"
plt.rcParams.update({
    "font.family": ["Microsoft YaHei", "Noto Sans SC", "SimHei"], "font.size": 9.5,
    "axes.titlesize": 10, "axes.labelsize": 9.5, "axes.spines.top": False, "axes.spines.right": False,
    "axes.unicode_minus": False, "svg.fonttype": "path", "savefig.bbox": "tight", "savefig.pad_inches": 0.03,
})
C1, C2, C3, GR = "#2b6cb0", "#c05621", "#2f855a", "#718096"

res = json.loads((OUT / "bias.json").read_text(encoding="utf-8"))
mean = dict(np.load(OUT / "bias_traj.npz"))
NV, RUNS, TRUE = res["videos"], res["runs"], res["theta_true_rank"]

fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.7), gridspec_kw={"width_ratios": [1.55, 1]})
ax = axes[0]
n = np.arange(NV + 1)
style = {"none": ("不更新", GR, ":"), "naive": ("只用标记（朴素做法）", C2, "-"),
         "model_mis": ("观测模型，ρ 设错 30%", C1, "--"), "model": ("观测模型，ρ 已知", C1, "-"),
         "joint": ("观测模型，ρ 与 θ 一起估计", C3, "-")}
for k, (name, col, ls) in style.items():
    ax.plot(n, np.exp(mean[k]), color=col, lw=1.6, ls=ls, label=name)
ax.axhline(TRUE, color="#222", lw=0.8)
ax.text(NV, TRUE * 0.96, f"真实值 {TRUE:,.0f}", fontsize=7.8, ha="right", va="top")
ax.set_yscale("log")
ax.set_ylim(1700, 10000)                       # room under the curves for the legend
ax.set_yticks([2000, 3000, 4000, 5000, 7000, 9000])
ax.set_yticklabels(["2k", "3k", "4k", "5k", "7k", "9k"])
ax.minorticks_off()
ax.set_xlabel("已看视频数")
ax.set_ylabel("θ 估计（50% 临界排名）")
ax.set_title(f"(a) 水平估计（{RUNS} 次模拟平均）")
ax.legend(fontsize=7, frameon=False, loc="lower right", ncol=2, columnspacing=1.0, handlelength=1.8)

ax = axes[1]
keys = ["none", "naive", "model", "joint"]
xs = np.arange(len(keys))
ms = [res["miss_last20"][k] * 100 for k in keys]
ex = [res["extra_last20"][k] for k in keys]
ax.bar(xs - 0.2, ms, 0.4, color=C2)
ax2 = ax.twinx()
ax2.bar(xs + 0.2, ex, 0.4, color=C1, alpha=0.75)
ax.set_xticks(xs)
ax.set_xticklabels(["不更新", "朴素", "ρ 已知", "一起估计"], fontsize=8)
ax.set_ylabel("漏注率 %（橙）", color=C2)
ax2.set_ylabel("每视频多注词数（蓝）", color=C1)
ax2.spines["top"].set_visible(False)
ax.set_title("(b) 最后 20 个视频的效果")
fig.tight_layout()
fig.savefig(OUT / "bias.svg")
fig.savefig(OUT / "bias_check.png", dpi=150)
plt.close(fig)
print("wrote", OUT / "bias.svg")
