"""Score the engine on simulated promotions whose true profit is known.

Run from the repo root: python -m validation.simulate
"""
import sys
from collections import Counter
from multiprocessing import Pool

import numpy as np
import pandas as pd

from promo_truth import LOST, MADE, UNKNOWN, Promo, analyze

WEEKDAY = np.array([.85, .85, .9, .95, 1.1, 1.25, 1.1])
PRICE, COST, DISCOUNT = 100.0, 70.0, 0.15   # break-even lift: +100%
SEED = 99


def simulate(rng, lift, noise=.08, days=364, base=60, dip=0.0, trend=0.0, hidden_event=0.0, promo_days=7):
    """dip: share of extra units borrowed from the week after. hidden_event: demand boost the user did not report."""
    t = np.arange(days)
    ar = np.zeros(days)
    for i in range(1, days):
        ar[i] = .6 * ar[i - 1] + rng.normal(0, noise)
    mu = base * WEEKDAY[t % 7] * (1 + .1 * np.sin(2 * np.pi * t / 364)) * np.exp(ar + trend * t / 364)
    s = days - 28
    e = s + promo_days
    mu[s:e] *= 1 + hidden_event
    normal = mu.copy()
    mu[s:e] *= 1 + lift
    mu[e:e + 7] -= np.minimum(dip * (mu - normal)[s:e].sum() / 7, mu[e:e + 7])
    units = rng.poisson(mu).astype(float)
    price = np.full(days, PRICE)
    price[s:e] *= 1 - DISCOUNT
    dates = pd.date_range("2025-01-06", periods=days)
    w = slice(s, e + 7)
    truth = (units[w] * (price[w] - COST)).sum() - normal[w].sum() * (PRICE - COST)
    df = pd.DataFrame({"date": dates, "units": units, "price": price})
    return df, Promo(str(dates[s].date()), str(dates[e - 1].date()), COST), truth


SCENARIOS = {
    "Lift 0%": dict(lift=0),
    "Lift 40%": dict(lift=.4),
    "Lift 80%": dict(lift=.8),
    "Lift 100% (break-even)": dict(lift=1.0),
    "Lift 130%": dict(lift=1.3),
    "Lift 200%": dict(lift=2.0),
    "Lift 40%, noisy": dict(lift=.4, noise=.18),
    "Lift 200%, noisy": dict(lift=2.0, noise=.18),
    "Lift 130%, half borrowed from next week": dict(lift=1.3, dip=.5),
    "Lift 200%, sales doubling yearly": dict(lift=2.0, trend=.7),
    "Lift 40%, slow seller (5/day)": dict(lift=.4, base=5),
    "Lift 200%, 5 months of history": dict(lift=2.0, days=154),
    "STRESS lift 80%, unreported +40% event": dict(lift=.8, hidden_event=.4),
}


def score(job):
    i, name, kw, n = job
    rng = np.random.default_rng([SEED, i])
    c = Counter()
    for _ in range(n):
        df, promo, truth = simulate(rng, **kw)
        r = analyze(df, promo)
        c["up"] += (r.sales_lift or 0) > 0
        c["unk" if r.verdict == UNKNOWN else "right" if r.verdict == (MADE if truth > 0 else LOST) else "wrong"] += 1
    return f"| {name} | " + " | ".join(f"{c[k] / n:.0%}" for k in ("up", "right", "wrong", "unk")) + " |"


def main(n=300):
    print("| Scenario | Sales looked up | Right | Wrong | Can't tell |\n|---|---|---|---|---|")
    with Pool() as pool:
        for row in pool.imap(score, [(i, k, v, n) for i, (k, v) in enumerate(SCENARIOS.items())]):
            print(row, flush=True)


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 300)
