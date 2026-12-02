"""Figures and simulations for the redesign report. Writes figs/*.svg and figs/results.json."""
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
OUT.mkdir(exist_ok=True)
plt.rcParams.update({
    "font.family": ["Microsoft YaHei", "SimHei"],
    "font.size": 9.5, "axes.titlesize": 10, "axes.labelsize": 9.5,
    "axes.spines.top": False, "axes.spines.right": False,
    "axes.unicode_minus": False, "svg.fonttype": "path",
    "figure.dpi": 100, "savefig.bbox": "tight", "savefig.pad_inches": 0.03,
})
C1, C2, C3, C4, GR = "#2b6cb0", "#c05621", "#2f855a", "#805ad5", "#718096"
RES = {}
N_LEMMA = 30000
ranks = np.arange(1, N_LEMMA + 1)
lnr = np.log(ranks)


def sig(x):
    return 1.0 / (1.0 + np.exp(-x))


def vhat(theta, a):
    return float(sig(a * (theta - lnr)).sum())


def solve_theta(target, a):
    lo, hi = 2.0, 14.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if vhat(mid, a) < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def rank_axis(ax, lo=300, hi=30000):
    ax.set_xscale("log")
    ax.set_xlim(lo, hi)
    ticks = [t for t in (500, 1000, 2000, 5000, 10000, 20000) if lo <= t <= hi]
    ax.set_xticks(ticks)
    ax.set_xticklabels([f"{t // 1000}k" if t >= 1000 else str(t) for t in ticks])
    ax.minorticks_off()


# ------------------------------------------------ Fig: same V-hat, different curves
def fig_irt():
    V = 8000
    a1, a2 = 4.0, 1.2
    t1, t2 = solve_theta(V, a1), solve_theta(V, a2)
    x = np.exp(np.linspace(np.log(300), np.log(30000), 400))
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.7))
    ax = axes[0]
    for t, a, col, name in ((t1, a1, C1, "用户甲"), (t2, a2, C2, "用户乙")):
        ax.plot(x, sig(a * (t - np.log(x))), color=col, lw=1.8,
                label=f"{name}：θ={t:.2f}, a={a:g}")
        ax.plot([math.exp(t)], [0.5], "o", color=col, ms=4)
    r0 = 3000
    p1, p2 = 1 - sig(a1 * (t1 - math.log(r0))), 1 - sig(a2 * (t2 - math.log(r0)))
    ax.axvline(r0, color=GR, lw=0.8, ls="--")
    ax.text(r0 / 1.12, 0.565, f"排名 3k 的词\n不认识概率：\n甲 {p1:.0%}　乙 {p2:.0%}", fontsize=8, va="top", ha="right", color="#333", bbox=dict(facecolor="white", edgecolor="none", pad=1.5))
    ax.axhline(0.5, color=GR, lw=0.6, ls=":")
    rank_axis(ax)
    ax.set_ylim(0, 1.02)
    ax.set_xlabel("单词难度（以词元频率排名表示，对数轴）")
    ax.set_ylabel("认识概率 P(know)")
    ax.set_title(f"(a) 两条曲线的 $\\hat V$ 都是 {V:,}")
    ax.legend(loc="lower left", fontsize=7.8, frameon=False)
    RES["irt"] = {"theta1": t1, "theta2": t2, "a1": a1, "a2": a2, "p_unknown_3k": [p1, p2],
                  "rank50_1": math.exp(t1), "rank50_2": math.exp(t2)}

    ax = axes[1]
    t, a, c = math.log(5000), 2.0, 0.25
    p = sig(a * (t - np.log(x)))
    ax.plot(x, p, color=C1, lw=1.8, label="真正认识的概率（2PL）")
    ax.plot(x, c + (1 - c) * p, color=C2, lw=1.8, ls="--", label="四选一答对的概率（3PL，c=0.25）")
    ax.axhline(c, color=GR, lw=0.6, ls=":")
    ax.text(330, c + 0.03, "瞎猜的底线 25%", fontsize=8, color=GR)
    rank_axis(ax)
    ax.set_ylim(0, 1.02)
    ax.set_xlabel("单词难度（词元频率排名，对数轴）")
    ax.set_title("(b) 四选一要扣除瞎猜：同一个人，θ=ln 5000")
    ax.legend(loc="lower left", fontsize=7.8, frameon=False)
    fig.tight_layout()
    fig.savefig(OUT / "irt.svg")
    plt.close(fig)


# ------------------------------------------------ Fig: CAT simulation
def p3(theta, a, b, c):
    return c + (1 - c) * sig(a * (theta - b))


def info3(theta, a, b, c):
    p = p3(theta, a, b, c)
    q = 1 - p
    return (a ** 2) * (q / p) * ((p - c) / (1 - c)) ** 2


def fig_cat():
    rng = np.random.default_rng(7)
    NB = 800
    b = rng.uniform(np.log(300), np.log(25000), NB)
    a = np.exp(rng.normal(np.log(2.0), 0.25, NB))
    C = 0.10                      # four options + "不认识" button: effective guessing rate (assumed)
    grid = np.linspace(3.5, 12.5, 901)
    MAXN, MINN, SD_STOP = 40, 12, 0.16

    def run(theta_true, mu0, adaptive, fixed_n=None):
        logpost = -0.5 * ((grid - mu0) / 0.8) ** 2
        used = np.zeros(NB, bool)
        trace = []
        n_max = fixed_n or MAXN
        for k in range(n_max):
            post = np.exp(logpost - logpost.max())
            post /= post.sum()
            est = float((grid * post).sum())
            sd = float(np.sqrt(((grid - est) ** 2 * post).sum()))
            trace.append((est, sd))
            if fixed_n is None and k >= MINN and sd < SD_STOP:
                break
            if adaptive:
                inf = info3(est, a, b, C)
                inf[used] = -1
                top = np.argsort(inf)[-5:]          # randomesque: one of the 5 most informative
                i = int(rng.choice(top))
            else:
                i = int(rng.choice(np.flatnonzero(~used)))
            used[i] = True
            y = rng.random() < p3(theta_true, a[i], b[i], C)
            pg = p3(grid, a[i], b[i], C)
            logpost += np.log(pg if y else 1 - pg)
        post = np.exp(logpost - logpost.max())
        post /= post.sum()
        est = float((grid * post).sum())
        sd = float(np.sqrt(((grid - est) ** 2 * post).sum()))
        trace.append((est, sd))
        return trace

    # one example run
    th_ex = math.log(5400)
    ex = run(th_ex, th_ex + 0.7, True)

    # many runs: RMSE vs number of items (fixed length), adaptive vs random
    thetas = rng.uniform(np.log(1500), np.log(15000), 300)
    mu0s = thetas + rng.normal(0, 0.6, thetas.size)
    L = 40
    err_ad = np.zeros((thetas.size, L + 1))
    err_rd = np.zeros((thetas.size, L + 1))
    lengths, final_err = [], []
    for j, (t, m) in enumerate(zip(thetas, mu0s)):
        tr = run(t, m, True, fixed_n=L)
        err_ad[j] = [e - t for e, _ in tr]
        tr = run(t, m, False, fixed_n=L)
        err_rd[j] = [e - t for e, _ in tr]
        tr = run(t, m, True)
        lengths.append(len(tr) - 1)
        final_err.append(tr[-1][0] - t)
    rmse_ad = np.sqrt((err_ad ** 2).mean(0))
    rmse_rd = np.sqrt((err_rd ** 2).mean(0))
    lengths = np.array(lengths)
    final_err = np.array(final_err)
    RES["cat"] = {
        "bank": NB, "c": C, "sd_stop": SD_STOP, "min_items": MINN, "max_items": MAXN,
        "len_median": float(np.median(lengths)), "len_p10": float(np.percentile(lengths, 10)),
        "len_p90": float(np.percentile(lengths, 90)),
        "final_rmse": float(np.sqrt((final_err ** 2).mean())),
        "final_rel_err_pct": float((math.exp(float(np.sqrt((final_err ** 2).mean()))) - 1) * 100),
        "rmse_ad_25": float(rmse_ad[25]), "rmse_rd_25": float(rmse_rd[25]),
        "rmse_rd_40": float(rmse_rd[40]), "rmse_ad_15": float(rmse_ad[15]),
        "items_random_to_match_ad25": int(np.argmax(rmse_rd <= rmse_ad[25])) if (rmse_rd <= rmse_ad[25]).any() else None,
    }

    fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.6))
    ax = axes[0]
    k = np.arange(len(ex))
    est = np.array([e for e, _ in ex])
    sd = np.array([s for _, s in ex])
    ax.fill_between(k, np.exp(est - sd), np.exp(est + sd), color=C1, alpha=0.18, lw=0, label="估计 ± 1 个标准误")
    ax.plot(k, np.exp(est), color=C1, lw=1.6, label="当前估计（50% 临界排名）")
    ax.axhline(math.exp(th_ex), color=C2, lw=1.0, ls="--", label="真实值（5,400）")
    ax.set_yscale("log")
    ax.set_yticks([3000, 5000, 8000, 12000])
    ax.set_yticklabels(["3k", "5k", "8k", "12k"])
    ax.minorticks_off()
    ax.set_xlabel("已答题数")
    ax.set_title(f"(a) 一次自适应测试：{len(ex) - 1} 题后停止")
    ax.legend(fontsize=7.6, frameon=False, loc="upper right")
    ax = axes[1]
    n = np.arange(L + 1)
    ax.plot(n, rmse_ad, color=C1, lw=1.8, label="自适应选题")
    ax.plot(n, rmse_rd, color=GR, lw=1.6, ls="--", label="随机选题（同一题库）")
    ax.set_xlabel("已答题数")
    ax.set_ylabel("θ 的均方根误差")
    ax.set_title("(b) 300 名模拟用户的平均误差")
    ax.set_ylim(0, None)
    ax.legend(fontsize=7.6, frameon=False)
    fig.tight_layout()
    fig.savefig(OUT / "cat.svg")
    plt.close(fig)


# ------------------------------------------------ Fig: decision rule
def fig_decision(rankmap):
    t, a, d = math.log(5400), 2.0, 0.35
    x = np.exp(np.linspace(np.log(300), np.log(30000), 400))
    fig, ax = plt.subplots(figsize=(6.6, 2.9))
    ax.plot(x, 1 - sig(a * (t - np.log(x))), color=GR, lw=1.2, ls="--", label="按测试水平 θ 计算")
    pu = 1 - sig(a * (t - d - np.log(x)))
    ax.plot(x, pu, color=C1, lw=2.0, label="看视频时（θ 减去折扣 δ=0.35）")
    for tau, name, col in ((0.3, "宁多勿缺 τ=0.3", C3), (0.5, "适中 τ=0.5", C4), (0.7, "精简 τ=0.7", C2)):
        ax.axhline(tau, color=col, lw=0.8, ls=":")
        ax.text(31500, tau, name, fontsize=7.8, color=col, va="center")
    words = ["decision", "funeral", "pillow", "mop", "petal"]
    for w in words:
        r = rankmap.get(w)
        if not r:
            continue
        p = 1 - sig(a * (t - d - math.log(r)))
        ax.plot([r], [p], "o", color=C1, ms=3.5)
        ax.annotate(w, (r, p), textcoords="offset points", xytext=(-4, 7), fontsize=7.8, ha="right")
    rank_axis(ax)
    ax.set_ylim(0, 1.02)
    ax.set_xlabel("单词难度（此处仅用词元频率排名近似，对数轴）")
    ax.set_ylabel("不认识的概率")
    ax.legend(fontsize=7.8, frameon=False, loc="upper left")
    fig.tight_layout()
    fig.savefig(OUT / "decision.svg")
    plt.close(fig)
    RES["decision"] = {w: {"rank": rankmap.get(w), "p_unknown": float(1 - sig(a * (t - d - math.log(rankmap[w])))), "p_unknown_test": float(1 - sig(a * (t - math.log(rankmap[w]))))} for w in words if rankmap.get(w)}


# ------------------------------------------------ Fig: selection bias in online updates
def fig_bias():
    rng = np.random.default_rng(11)
    a = 2.0
    theta_true = math.log(5000)
    theta0, sd0 = math.log(9000), 0.30
    tau = 0.3
    rho_u, rho_k, eps = 0.40, 0.10, 0.01
    NV, NW, RUNS = 80, 120, 200
    grid = np.linspace(5.5, 11.5, 601)
    prior = -0.5 * ((grid - theta0) / sd0) ** 2

    def p_know(th, b):
        return sig(a * (th - b))

    out = {k: np.zeros((RUNS, NV + 1)) for k in ("none", "naive", "model", "model_mis")}
    miss = {k: np.zeros((RUNS, NV)) for k in out}
    extra = {k: np.zeros((RUNS, NV)) for k in out}
    for run in range(RUNS):
        state = {k: {"ll": prior.copy(), "est": theta0} for k in out}
        for k in out:
            out[k][run, 0] = theta0
        for v in range(NV):
            lr = rng.normal(np.log(3000), 1.0, NW)
            b = np.clip(lr, np.log(800), np.log(30000))
            know = rng.random(NW) < p_know(theta_true, b)
            u = rng.random(NW)
            for k, st in state.items():
                glossed = (1 - p_know(st["est"], b)) > tau
                mark_unk = (~glossed) & (((~know) & (u < rho_u)) | (know & (u < eps)))
                dismiss = glossed & know & (u < rho_k)
                miss[k][run, v] = ((~know) & (~glossed)).sum() / max(1, (~know).sum())
                extra[k][run, v] = (know & glossed).sum()
                if k == "none":
                    pass
                elif k == "naive":
                    pk = p_know(grid[:, None], b[None, :])
                    st["ll"] += np.log(1 - pk[:, mark_unk] + 1e-12).sum(1) + np.log(pk[:, dismiss] + 1e-12).sum(1)
                else:
                    ru, rk, ep = (rho_u, rho_k, eps) if k == "model" else (rho_u * 0.7, rho_k * 1.3, eps)
                    pk = p_know(grid[:, None], b[None, :])
                    g = glossed[None, :]
                    p_mark = np.where(g, 0.0, ru * (1 - pk) + ep * pk)
                    p_dis = np.where(g, rk * pk, 0.0)
                    ll = np.where(mark_unk[None, :], np.log(p_mark + 1e-12),
                                  np.where(dismiss[None, :], np.log(p_dis + 1e-12),
                                           np.log(1 - p_mark - p_dis + 1e-12)))
                    st["ll"] += ll.sum(1)
                if k != "none":
                    post = np.exp(st["ll"] - st["ll"].max())
                    st["est"] = float(grid[np.argmax(post)])
                out[k][run, v + 1] = st["est"]
    mean = {k: v.mean(0) for k, v in out.items()}
    RES["bias"] = {
        "theta_true": theta_true, "theta0": theta0, "rho_u": rho_u, "rho_k": rho_k, "eps": eps,
        "final_rank50": {k: float(np.exp(v[-1])) for k, v in mean.items()},
        "miss_last20": {k: float(v[:, -20:].mean()) for k, v in miss.items()},
        "extra_last20": {k: float(v[:, -20:].mean()) for k, v in extra.items()},
        "videos": NV, "words_per_video": NW, "runs": RUNS,
    }
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.6), gridspec_kw={"width_ratios": [1.5, 1]})
    ax = axes[0]
    n = np.arange(NV + 1)
    style = {"none": ("不更新", GR, ":"), "naive": ("只用标记（朴素做法）", C2, "-"),
             "model": ("观测模型（含“看到未操作”）", C1, "-"), "model_mis": ("观测模型，ρ 设错 30%", C1, "--")}
    for k, (name, col, ls) in style.items():
        ax.plot(n, np.exp(mean[k]), color=col, lw=1.7, ls=ls, label=name)
    ax.axhline(math.exp(theta_true), color="#222", lw=0.8)
    ax.text(NV, math.exp(theta_true) * 1.04, "真实值 5,000", fontsize=7.8, ha="right")
    ax.set_yscale("log")
    ax.set_yticks([1000, 2000, 5000, 9000])
    ax.set_yticklabels(["1k", "2k", "5k", "9k"])
    ax.minorticks_off()
    ax.set_xlabel("已看视频数")
    ax.set_ylabel("θ 估计（50% 临界排名）")
    ax.set_title("(a) 水平估计随观看的变化（200 次模拟平均）")
    ax.legend(fontsize=7.4, frameon=False, loc="lower left")
    ax = axes[1]
    keys = list(style)
    xs = np.arange(len(keys))
    ms = [RES["bias"]["miss_last20"][k] * 100 for k in keys]
    ex = [RES["bias"]["extra_last20"][k] for k in keys]
    ax.bar(xs - 0.2, ms, 0.4, color=C2, label="漏注率 %")
    ax2 = ax.twinx()
    ax2.bar(xs + 0.2, ex, 0.4, color=C1, alpha=0.75, label="每个视频多注的词数")
    ax.set_xticks(xs)
    ax.set_xticklabels(["不更新", "朴素", "观测模型", "ρ 设错"], fontsize=8)
    ax.set_ylabel("漏注率 %（后 20 个视频）", color=C2)
    ax2.set_ylabel("多注词数 / 视频", color=C1)
    ax2.spines["top"].set_visible(False)
    ax.set_title("(b) 后 20 个视频的效果")
    fig.tight_layout()
    fig.savefig(OUT / "bias.svg")
    plt.close(fig)


if __name__ == "__main__":
    rank_file = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    rankmap = {}
    if rank_file and rank_file.exists():
        for i, w in enumerate(rank_file.read_text(encoding="utf-8").splitlines(), 1):
            rankmap.setdefault(w, i)
    fig_irt()
    fig_decision(rankmap)
    fig_cat()
    (OUT / "results.json").write_text(json.dumps(RES, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(RES, ensure_ascii=False, indent=1))
