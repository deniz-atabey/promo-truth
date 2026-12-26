import numpy as np
import pandas as pd
import pytest

from promo_truth import LOST, MADE, UNKNOWN, Promo, analyze
from promo_truth.engine import prepare
from validation.simulate import simulate

S, E = "2025-10-06", "2025-10-12"   # Monday to Sunday


def flat(promo_units=10, after=10, days=350, price=100.0, promo_price=85.0):
    d = pd.date_range("2025-01-06", periods=days)
    df = pd.DataFrame({"date": d, "units": 10.0, "price": price})
    p = (d >= S) & (d <= E)
    a = (d > E) & (d <= "2025-10-19")
    df.loc[p, "units"], df.loc[p, "price"], df.loc[a, "units"] = promo_units, promo_price, after
    return df


def test_profit_matches_hand_calculation():
    # 7 days x 30 units x 15 margin = 3150; normal: 7 x 10 x 30 = 2100
    r = analyze(flat(30), Promo(S, E, 70))
    assert r.profit == pytest.approx(1050)
    assert r.sales_lift == pytest.approx(2.0)
    assert r.breakeven_lift == pytest.approx(1.0)
    assert r.verdict == MADE


def test_sales_up_but_money_lost():
    r = analyze(flat(14), Promo(S, E, 70))
    assert r.sales_lift == pytest.approx(.4) and r.verdict == LOST


def test_dip_afterwards_and_fixed_cost_are_charged():
    # dip: 7 x 5 x 30 = 1050 lost
    assert analyze(flat(30, after=5), Promo(S, E, 70)).profit == pytest.approx(0)
    r = analyze(flat(30), Promo(S, E, 70, fixed_cost=2000))
    assert r.profit == pytest.approx(-950) and r.verdict == LOST


def test_selling_below_cost_cannot_break_even():
    r = analyze(flat(50, promo_price=65), Promo(S, E, 70))
    assert r.breakeven_lift is None and r.verdict == LOST


def test_short_history_gives_no_verdict():
    r = analyze(flat(30).query("date >= '2025-09-01'"), Promo(S, E, 70))
    assert r.verdict == UNKNOWN and r.fake_promos_independent < 12


def test_medium_history_can_show_a_loss_but_not_a_win():
    since = "date >= '2025-08-01'"
    assert analyze(flat(30).query(since), Promo(S, E, 70)).verdict == UNKNOWN
    assert analyze(flat(14).query(since), Promo(S, E, 70)).verdict == LOST


def test_untrustworthy_data_gives_no_verdict(monkeypatch):
    monkeypatch.setattr("promo_truth.engine._false_alarms", lambda *a: 0.35)
    r = analyze(flat(30), Promo(S, E, 70))
    assert r.verdict == UNKNOWN and "35%" in r.reasons[0]


def test_other_promo_soon_after_shortens_the_check():
    r = analyze(flat(30), Promo(S, E, 70), other_promos=[("2025-10-15", "2025-10-18")])
    assert r.units_after == 20 and r.warnings


def test_holiday_overlap_gives_no_verdict():
    assert analyze(flat(30), Promo(S, E, 70), unusual_days=["2025-10-08"]).verdict == UNKNOWN


def test_missing_days_stay_missing():
    df = flat(30)
    df = df[df["date"] != "2025-10-08"]
    assert analyze(df, Promo(S, E, 70)).verdict == UNKNOWN
    assert analyze(df, Promo(S, E, 70), missing_as_zero=True).units_promo == 180
    assert np.isnan(prepare(pd.DataFrame({"date": ["2025-01-01"], "units": [None]}))["units"].iloc[0])


def test_earlier_promo_does_not_inflate_baseline():
    df = flat(30)
    old = df["date"].between("2025-09-15", "2025-09-21")
    df.loc[old, "units"] = 100
    r = analyze(df, Promo(S, E, 70), other_promos=[("2025-09-15", "2025-09-21")])
    assert r.baseline_promo == pytest.approx(70)


def test_low_volume_gives_no_verdict():
    df = flat(3, after=1)
    df.loc[df["date"] < S, "units"] = 1
    assert analyze(df, Promo(S, E, 70)).verdict == UNKNOWN


@pytest.mark.parametrize("bad", [
    dict(start=E, end=S, unit_cost=70), dict(start="2030-01-01", end="2030-01-07", unit_cost=70),
    dict(start=S, end=E, unit_cost=120)])
def test_bad_input_is_rejected(bad):
    with pytest.raises(ValueError):
        analyze(flat(), Promo(**bad))


def test_overlapping_promos_are_rejected():
    with pytest.raises(ValueError):
        analyze(flat(), Promo(S, E, 70), other_promos=[("2025-10-10", "2025-10-14")])


def test_wrong_verdicts_are_rare_near_break_even():
    rng = np.random.default_rng(1)
    wrong = 0
    for _ in range(60):
        df, promo, truth = simulate(rng, lift=1.0)
        v = analyze(df, promo).verdict
        wrong += (v == MADE and truth < 0) or (v == LOST and truth > 0)
    assert wrong <= 6


def test_frequent_promotions_use_the_nearest_normal_weeks():
    df = flat(30)
    past = [(f"2025-{a}", f"2025-{b}") for a, b in [("08-18", "08-24"), ("09-01", "09-07"), ("09-15", "09-21")]]
    for a, b in past:
        df.loc[df["date"].between(a, b), "units"] = 100
    r = analyze(df, Promo(S, E, 70), other_promos=past)
    assert r.baseline_promo == pytest.approx(70) and r.verdict == MADE
