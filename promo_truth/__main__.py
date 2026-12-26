"""python -m promo_truth sales.csv --start 2025-10-06 --end 2025-10-12 --cost 70"""
import argparse
import json

import pandas as pd

from .engine import Promo, analyze


def main():
    p = argparse.ArgumentParser(prog="promo_truth", description="Did the promotion make money?")
    p.add_argument("csv", help="columns: date, units, price (optional), sku (optional)")
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p.add_argument("--cost", type=float, required=True, help="unit cost")
    p.add_argument("--sku")
    p.add_argument("--regular-price", type=float)
    p.add_argument("--promo-price", type=float)
    p.add_argument("--fixed-cost", type=float, default=0)
    p.add_argument("--post-days", type=int, default=7)
    p.add_argument("--unusual", nargs="*", default=[], metavar="DATE", help="holidays, stockouts, closures")
    p.add_argument("--other-promo", nargs=2, action="append", default=[], metavar=("START", "END"))
    p.add_argument("--missing-as-zero", action="store_true", help="days not in the file had no sales")
    p.add_argument("--json", action="store_true")
    a = p.parse_args()

    df = pd.read_csv(a.csv, dtype={"sku": str})
    try:
        if "sku" in df:
            if a.sku:
                df = df[df["sku"] == a.sku]
                if df.empty:
                    raise ValueError(f"SKU {a.sku} is not in the file.")
            elif df["sku"].nunique() > 1:
                raise ValueError("The file has several SKUs. Choose one with --sku.")
        r = analyze(df, Promo(a.start, a.end, a.cost, a.regular_price, a.promo_price, a.fixed_cost, a.post_days),
                    a.other_promo, a.unusual, a.missing_as_zero)
    except ValueError as e:
        p.error(str(e))
    if a.json:
        print(json.dumps(r.to_dict(), indent=2))
        return
    print(f"\n{r.verdict}\n{' '.join(r.reasons)}\n")
    if r.sales_lift is not None:
        print(f"Sales during promotion   {r.units_promo:,.0f} vs {r.baseline_promo:,.0f} normally ({r.sales_lift:+.0%})")
        print(f"Sales afterwards         {r.units_after:,.0f} vs {r.baseline_after:,.0f} normally")
        be = "impossible at this price" if r.breakeven_lift is None else f"{r.breakeven_lift:+.0%}"
        print(f"Lift needed to break even {be}")
        print(f"Profit incl. days after  {r.profit:+,.0f}")
    if r.profit_low is not None:
        print(f"  range                  {r.profit_low:+,.0f} to {r.profit_high:+,.0f}")
    if r.profit_during is not None:
        print(f"Promotion days only      {r.profit_during:+,.0f}")
        print(f"  range                  {r.profit_during_low:+,.0f} to {r.profit_during_high:+,.0f}")
        print(f"Confidence level         {r.confidence:.0%}")
        print(f"Fake promotions          {r.fake_promos} tested ({r.fake_promos_independent} non-overlapping); "
              f"sales looked up in {r.fake_looked_up:.0%}")
        if r.false_alarm_rate is not None:
            print(f"False alarms             {r.false_alarm_rate:.0%}")
    for w in r.warnings:
        print("Note:", w)


if __name__ == "__main__":
    main()
