"""Test the engine on a year of real grocery sales (Complete Journey, 2017, CC0).

    git clone --depth 1 https://github.com/bradleyboehmke/completejourney
    pip install -r requirements-validation.txt
    python -m validation.real_data completejourney/data

The rules below were fixed before looking at any result.
"""
import json
import sys
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

from promo_truth import LOST, MADE, UNKNOWN, Promo, analyze

MIN_DAYS_SOLD = 250          # out of 365
MIN_UNITS_PER_WEEK = 35
PROMO_BELOW, NORMAL_ABOVE = .90, .95   # weekly price / regular price; in between counts as neither
MARGINS = (.20, .30, .40)    # ASSUMED: the data has no cost
SKIP = {"FUEL", "MISCELLANEOUS", "COUPON"}
# Monday-to-Sunday weeks that hold, or lead up to, a major US holiday
HOLIDAY_WEEKS = ["2017-01-02", "2017-04-10", "2017-05-22", "2017-05-29", "2017-06-26", "2017-07-03",
                 "2017-08-28", "2017-09-04", "2017-11-13", "2017-11-20", "2017-12-18", "2017-12-25"]
WEEK = pd.Timedelta(days=7)
OUT = Path(__file__).parent


def load(folder):
    import pyreadr
    read = lambda f: next(iter(pyreadr.read_r(str(Path(folder) / f)).values()))
    t, p = read("transactions.rds"), read("products.rda")
    # Stored in UTC; the dataset's own weeks line up Monday-Sunday in New York time
    t["date"] = (t["transaction_timestamp"].dt.tz_localize("UTC").dt.tz_convert("America/New_York")
                 .dt.tz_localize(None).dt.normalize())
    t = t[t["date"] >= "2017-01-02"].merge(p[["product_id", "department", "product_type"]], on="product_id")
    t = t[~t["department"].isin(SKIP) & t["department"].notna() & (t["quantity"] > 0)]
    d = t.groupby(["product_id", "date"], as_index=False).agg(units=("quantity", "sum"), revenue=("sales_value", "sum"))
    s = d.groupby("product_id").agg(days=("date", "size"), units=("units", "sum"))
    keep = s.index[(s["days"] >= MIN_DAYS_SOLD) & (s["units"] / 52 >= MIN_UNITS_PER_WEEK)]
    names = p.set_index("product_id")["product_type"]
    return [(i, names[i], g) for i, g in d[d["product_id"].isin(keep)].groupby("product_id")]


def runs(weeks):
    out = []
    for w in weeks:
        if out and w - out[-1][1] == WEEK:
            out[-1][1] = w
        else:
            out.append([w, w])
    return [(a, b + WEEK - pd.Timedelta(days=1)) for a, b in out]


def label(g):
    """Split a product's weeks into normal, promotion and unclear, using price only."""
    w = g.assign(week=g["date"] - pd.to_timedelta(g["date"].dt.weekday, unit="D")).groupby("week")[["units", "revenue"]].sum()
    w = w.reindex(pd.date_range("2017-01-02", "2017-12-25", freq="7D"))
    price = w["revenue"] / w["units"]
    regular = price.rolling(13, center=True, min_periods=5).quantile(.75)
    r = price / regular
    return pd.DataFrame({"price": price, "regular": regular, "promo": r < PROMO_BELOW, "normal": r >= NORMAL_ABOVE})


def study(job):
    pid, name, g = job
    day = g.set_index("date")[["units", "revenue"]].reindex(pd.date_range("2017-01-02", "2017-12-31"))
    day["price"] = day["revenue"] / day["units"]
    df = day.rename_axis("date").reset_index()[["date", "units", "price"]]
    lab = label(g)
    holidays = pd.DatetimeIndex(HOLIDAY_WEEKS)
    off = [str((h + pd.Timedelta(days=i)).date()) for h in holidays for i in range(7)]
    other = runs(lab.index[~lab["normal"]])
    fakes, reals = [], []
    prev_normal = lab["normal"].shift(1, fill_value=False)

    # Fake promotions: judge ordinary weeks using only what was known at the time
    for w in lab.index[lab["normal"] & prev_normal & ~lab.index.isin(holidays)]:
        end = w + pd.Timedelta(days=6)
        known = df[df["date"] <= end]
        # the week after another promotion is not normal either
        past = [(a, min(b + WEEK, w - pd.Timedelta(days=1))) for a, b in other if b < w]
        price = float(lab.at[w, "regular"])
        r = analyze(known, Promo(str(w.date()), str(end.date()), price * .7, price, price, post_days=0),
                    past, off, missing_as_zero=True)
        if r.sales_lift is None:
            continue
        before = known.loc[known["date"].between(w - WEEK, w - pd.Timedelta(days=1)), "units"].sum()
        fakes.append(dict(product=pid, week=str(w.date()), lift=r.sales_lift, vs_last_week=r.units_promo / before - 1,
                          verdict=r.verdict, judged=r.false_alarm_rate is not None,
                          distrusted="cannot be trusted" in r.reasons[0]))

    # Real price cuts: start after a normal week, last at most two weeks, no holiday
    for a, b in runs(lab.index[lab["promo"]]):
        weeks = pd.date_range(a, b, freq="7D")
        if a == lab.index[0] or not prev_normal[a] or len(weeks) > 2 or weeks.isin(holidays).any():
            continue
        rest = [(x, y) for x, y in runs(lab.index[~lab["normal"] & ~lab.index.isin(weeks)])]
        regular = float(lab.at[a - WEEK, "regular"])
        row = dict(product=pid, name=name, start=str(a.date()), end=str(b.date()))
        for m in MARGINS:
            r = analyze(df, Promo(str(a.date()), str(b.date()), regular * (1 - m), regular), rest, off, missing_as_zero=True)
            row |= {f"verdict_{m:.0%}": r.verdict}
            if m == .30:
                row |= dict(lift=r.sales_lift, discount=1 - r.promo_price / regular if r.promo_price else None,
                            breakeven=r.breakeven_lift, reason=r.reasons[0], result=r.to_dict())
        reals.append(row)
    return fakes, reals, int(lab["normal"].sum())


def main(folder):
    jobs = load(folder)
    with Pool() as pool:
        res = pool.map(study, jobs, chunksize=4)
    f = pd.DataFrame([x for r in res for x in r[0]])
    p = pd.DataFrame([x for r in res for x in r[1]])
    j = f[f["judged"]]
    out = {
        "products": len(jobs), "fake_promos": len(f), "products_with_fakes": int(f["product"].nunique()),
        "fake_up_vs_baseline": float((f["lift"] > 0).mean()),
        "fake_up_10pct_vs_baseline": float((f["lift"] >= .10).mean()),
        "fake_up_20pct_vs_baseline": float((f["lift"] >= .20).mean()),
        "fake_up_10pct_vs_last_week": float((f["vs_last_week"] >= .10).mean()),
        "fake_up_20pct_vs_last_week": float((f["vs_last_week"] >= .20).mean()),
        "fake_lift_abs_median": float(f["lift"].abs().median()),
        "fakes_with_enough_history": len(j), "products_judged": int(j["product"].nunique()),
        "fake_verdicts": dict(Counter(j["verdict"])),
        "false_verdict_rate": float((j["verdict"] != UNKNOWN).mean()),
        "false_win_rate": float((j["verdict"] == MADE).mean()),
        "distrusted": float(j["distrusted"].mean()),
        "real_promos": len(p), "real_products": int(p["product"].nunique()),
        "real_with_baseline": int(p["lift"].notna().sum()),
        "real_sales_up": float((p["lift"].dropna() > 0).mean()),
        "real_median_discount": float(p["discount"].median()), "real_median_lift": float(p["lift"].median()),
        "real_verdicts": {f"{m:.0%}": dict(Counter(p[f"verdict_{m:.0%}"])) for m in MARGINS},
        "real_unknown_reasons_30%": dict(Counter(p.loc[p["verdict_30%"] == UNKNOWN, "reason"].str.replace(r"\d+", "N", regex=True))),
    }
    (OUT / "real_results.json").write_text(json.dumps(out, indent=2))
    print(json.dumps(out, indent=2))
    f.to_csv(OUT / "fake_promos.csv", index=False)
    p.drop(columns="result").to_csv(OUT / "real_promos.csv", index=False)


if __name__ == "__main__":
    main(sys.argv[1])
