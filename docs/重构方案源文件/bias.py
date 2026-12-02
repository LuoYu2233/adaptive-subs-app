"""Selection-bias simulation for the online loop (writes figs/bias.json and figs/bias_traj.npz; run bias_plot.py to draw figs/bias.svg).

Strategies: no update / naive (marks only) / observation model with the true reporting rates /
observation model with rates off by 30% / observation model estimating the rates jointly with theta.
"""
import json
import math
import sys
from pathlib import Path

import numpy as np
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

sys.stdout.reconfigure(encoding="utf-8")
OUT = Path(__file__).parent / "figs"
plt.rcParams.update({
    "font.family": ["Microsoft YaHei", "Noto Sans SC", "SimHei"], "font.size": 9.5,
    "axes.titlesize": 10, "axes.labelsize": 9.5, "axes.spines.top": False, "axes.spines.right": False,
    "axes.unicode_minus": False, "svg.fonttype": "path", "savefig.bbox": "tight", "savefig.pad_inches": 0.03,
})
C1, C2, C3, GR = "#2b6cb0", "#c05621", "#2f855a", "#718096"


def sig(x):
    return 1.0 / (1.0 + np.exp(-x))


rng = np.random.default_rng(11)
A = 2.0
THETA_TRUE = math.log(5000)
THETA0, SD0 = math.log(9000), 0.30
TAU = 0.3
RHO_U, RHO_K, EPS = 0.40, 0.10, 0.01
NV, NW, RUNS = 80, 120, 100

G = np.linspace(5.5, 11.5, 241)                    # theta grid
RU = np.linspace(0.05, 0.95, 10)                   # reporting rate grid (unknown, not glossed)
RK = np.linspace(0.02, 0.50, 7)                    # dismiss rate grid (known, glossed)
prior_t = -0.5 * ((G - THETA0) / SD0) ** 2
beta = lambda x: 0.5 * np.log(x) + 0.5 * np.log(1 - x)      # Beta(1.5, 1.5): vague
prior_joint = prior_t[:, None, None] + beta(RU)[None, :, None] + beta(RK / 0.6)[None, None, :]

KEYS = ["none", "naive", "model", "model_mis", "joint"]
traj = {k: np.zeros((RUNS, NV + 1)) for k in KEYS}
miss = {k: np.zeros((RUNS, NV)) for k in KEYS}
extra = {k: np.zeros((RUNS, NV)) for k in KEYS}

for run in range(RUNS):
    st = {k: {"est": THETA0} for k in KEYS}
    st["naive"]["ll"] = prior_t.copy()
    st["model"]["ll"] = prior_t.copy()
    st["model_mis"]["ll"] = prior_t.copy()
    st["joint"]["ll"] = prior_joint.copy()
    for k in KEYS:
        traj[k][run, 0] = THETA0
    for v in range(NV):
        b = np.clip(rng.normal(np.log(3000), 1.0, NW), np.log(800), np.log(30000))
        know = rng.random(NW) < sig(A * (THETA_TRUE - b))
        u = rng.random(NW)
        for k in KEYS:
            s = st[k]
            glossed = (1 - sig(A * (s["est"] - b))) > TAU
            mark = (~glossed) & (((~know) & (u < RHO_U)) | (know & (u < EPS)))
            dismiss = glossed & know & (u < RHO_K)
            miss[k][run, v] = ((~know) & (~glossed)).sum() / max(1, (~know).sum())
            extra[k][run, v] = (know & glossed).sum()
            if k == "none":
                traj[k][run, v + 1] = s["est"]
                continue
            pk = sig(A * (G[:, None] - b[None, :]))                      # (grid, words)
            if k == "naive":
                s["ll"] += np.log(1 - pk[:, mark] + 1e-12).sum(1) + np.log(pk[:, dismiss] + 1e-12).sum(1)
            elif k in ("model", "model_mis"):
                ru, rk = (RHO_U, RHO_K) if k == "model" else (RHO_U * 0.7, RHO_K * 1.3)
                pm = np.where(glossed, 0.0, ru * (1 - pk) + EPS * pk)
                pd = np.where(glossed, rk * pk, 0.0)
                ll = np.where(mark, np.log(pm + 1e-12), np.where(dismiss, np.log(pd + 1e-12), np.log(1 - pm - pd + 1e-12)))
                s["ll"] += ll.sum(1)
            else:                                                        # joint over (theta, rho_u, rho_k)
                g = glossed
                # words not glossed: marked or silent; glossed: dismissed or silent
                pkn = pk[:, ~g]                                          # (T, n1)
                m1 = mark[~g]
                pm = RU[None, :, None] * (1 - pkn[:, None, :]) + EPS * pkn[:, None, :]     # (T, RU, n1)
                ll_n = np.where(m1[None, None, :], np.log(pm + 1e-12), np.log(1 - pm + 1e-12)).sum(2)   # (T, RU)
                pkg = pk[:, g]
                d1 = dismiss[g]
                pd = RK[None, :, None] * pkg[:, None, :]                  # (T, RK, n2)
                ll_g = np.where(d1[None, None, :], np.log(pd + 1e-12), np.log(1 - pd + 1e-12)).sum(2)    # (T, RK)
                s["ll"] += ll_n[:, :, None] + ll_g[:, None, :]
            if k == "joint":
                post = np.exp(s["ll"] - s["ll"].max())
                s["est"] = float(G[np.argmax(post.sum((1, 2)))])
            else:
                s["est"] = float(G[np.argmax(s["ll"])])
            traj[k][run, v + 1] = s["est"]
    if run % 20 == 0:
        print("run", run, {k: round(math.exp(st[k]["est"])) for k in KEYS}, flush=True)

mean = {k: v.mean(0) for k, v in traj.items()}
np.savez(OUT / "bias_traj.npz", **{k: v for k, v in mean.items()})
res = {
    "theta_true_rank": math.exp(THETA_TRUE), "theta0_rank": math.exp(THETA0),
    "rho_u": RHO_U, "rho_k": RHO_K, "eps": EPS, "videos": NV, "words_per_video": NW, "runs": RUNS, "tau": TAU,
    "final_rank50": {k: float(np.exp(v[-1])) for k, v in mean.items()},
    "rank50_after20": {k: float(np.exp(v[20])) for k, v in mean.items()},
    "miss_last20": {k: float(v[:, -20:].mean()) for k, v in miss.items()},
    "extra_last20": {k: float(v[:, -20:].mean()) for k, v in extra.items()},
}
(OUT / "bias.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(res, ensure_ascii=False, indent=1))

# The figure is drawn by bias_plot.py from figs/bias_traj.npz and figs/bias.json.
