"""Did the promotion make money, once normal sales are taken into account?

1. Baseline: what the product normally sells, by weekday, over recent clean weeks.
2. Fake promotions: the same calculation on every stretch with no promotion. The
   true effect there is zero, so whatever it "finds" is the method's own error.
3. Verdict: the profit range implied by those errors. If it spans zero, or the
   fake promotions fail, the answer is "can't tell".
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

MADE, LOST, UNKNOWN = "MADE MONEY", "LOST MONEY", "CAN'T TELL"

BASELINE_WEEKS = 6          # most recent normal weeks to average
LOOKBACK_WEEKS = 13         # how far back to search for them
MIN_BASELINE_WEEKS = 4
MIN_FAKE_PROMOS = 12        # non-overlapping
MIN_BASELINE_UNITS = 20     # below this, counts are too small to judge
MAX_FALSE_ALARM = 0.20      # target is 0.10; above this the method is not trusted


@dataclass(frozen=True)
class Promo:
    start: str
    end: str                          # inclusive
    unit_cost: float
    regular_price: float | None = None  # default: median price on clean days before
    promo_price: float | None = None    # default: revenue / units during the promotion
    fixed_cost: float = 0.0             # ads, displays, flyers
    post_days: int = 7                  # days after, to catch stock-up buying


@dataclass
class Result:
    verdict: str
    reasons: list[str]
    warnings: list[str] = field(default_factory=list)
    units_promo: float | None = None
    baseline_promo: float | None = None
    sales_lift: float | None = None
    units_after: float | None = None
    baseline_after: float | None = None
    regular_price: float | None = None
    promo_price: float | None = None
    profit_during: float | None = None       # promotion days only
    profit_during_low: float | None = None
    profit_during_high: float | None = None
    profit: float | None = None              # including the days after
    profit_low: float | None = None
    profit_high: float | None = None
    confidence: float | None = None
    breakeven_lift: float | None = None      # None: no lift can break even
    lift_to_prove_win: float | None = None
    fake_promos: int = 0
    fake_promos_independent: int = 0
    fake_looked_up: float | None = None      # share where sales were above baseline
    fake_beat_real: float | None = None      # share with a lift at least this big
    false_alarm_rate: float | None = None
    code: str = ""                           # why there is no verdict, for the app
    baseline_daily: dict = field(default_factory=dict, repr=False)   # date -> normal units
    fake_lifts: list = field(default_factory=list, repr=False)

    def to_dict(self) -> dict:
        d = asdict(self)
        del d["baseline_daily"], d["fake_lifts"]
        return d


def _dates(values) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(pd.to_datetime(list(values))).normalize()


def prepare(sales: pd.DataFrame, missing_as_zero: bool = False) -> pd.DataFrame:
    """One row per calendar day. Needs date and units; price is optional."""
    lacking = {"date", "units"} - set(sales.columns)
    if lacking:
        raise ValueError(f"Missing column(s): {', '.join(sorted(lacking))}")
    df = sales.copy()
    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    df["units"] = pd.to_numeric(df["units"])
    if df["date"].isna().any():
        raise ValueError("Some rows have no valid date.")
    if (df["units"] < 0).any():
        raise ValueError("Negative units found. Handle returns separately first.")
    if "price" in df:
        df["price"] = pd.to_numeric(df["price"])
        df["revenue"] = df["units"] * df["price"]
    else:
        df["revenue"] = np.nan
    # min_count keeps a missing value missing instead of turning it into 0
    day = df.groupby("date")[["units", "revenue"]].sum(min_count=1).asfreq("D")
    if missing_as_zero:
        day["units"] = day["units"].fillna(0.0)
    return day


def _window_sums(y, clean, starts, length):
    """Actual and baseline totals for windows starting at each index."""
    offs = np.arange(length)
    actual = y[starts[:, None] + offs]
    lag = 7 * np.arange(1, LOOKBACK_WEEKS + 1)
    idx = starts[:, None, None] - lag[None, :, None] + np.arange(7)[None, None, :]
    ok = idx >= 0
    safe = np.where(ok, idx, 0)
    usable = ok & clean[safe]
    usable &= np.cumsum(usable, axis=1) <= BASELINE_WEEKS   # keep the nearest ones
    hist = np.where(usable, y[safe], np.nan)
    n = np.isfinite(hist).sum(axis=1)
    mean = np.where(n >= MIN_BASELINE_WEEKS, np.nansum(hist, axis=1) / np.maximum(n, 1), np.nan)
    return actual, mean[:, offs % 7]


def _log_ratio(actual, base):
    return np.log((actual + 0.5) / (base + 0.5))


def _interval(errors, n_indep, target):
    """Error quantiles, widened because only n_indep of them are independent."""
    tail = (1 - target) / 2
    q = min(1.0, (1 - tail) * (n_indep + 1) / n_indep)
    return np.quantile(errors, 1 - q), np.quantile(errors, q)


def _independent(starts, length):
    count, nxt = 0, -1
    for s in starts:
        if s >= nxt:
            count, nxt = count + 1, s + length
    return count


def _false_alarms(errors, starts, length, target):
    """Judge each fake promotion using only the ones that do not overlap it."""
    hits = total = 0
    for i, s in enumerate(starts):
        keep = np.abs(starts - s) >= length
        n = _independent(starts[keep], length)
        if n < MIN_FAKE_PROMOS - 2:
            continue
        lo, hi = _interval(errors[keep], n, target)
        total += 1
        hits += errors[i] < lo or errors[i] > hi
    return float(hits / total) if total else None


@dataclass
class _Fakes:
    errors: np.ndarray
    count: int
    independent: int
    lo: float = np.nan
    hi: float = np.nan
    false_alarms: float | None = None
    confidence: float | None = None


def _fakes(y, clean, length, target) -> _Fakes:
    """Run the method on every stretch of `length` normal days."""
    starts = np.arange(0, len(y) - length + 1)
    bad = np.concatenate([[0], np.cumsum(~clean)])
    starts = starts[bad[starts + length] - bad[starts] == 0]
    if not len(starts):
        return _Fakes(np.array([]), 0, 0)
    actual, base = _window_sums(y, clean, starts, length)
    good = np.isfinite(base).all(axis=1)
    starts, errors = starts[good], _log_ratio(actual[good].sum(1), base[good].sum(1))
    n = _independent(starts, length)
    if n < MIN_FAKE_PROMOS:
        return _Fakes(errors, len(starts), n)
    return _Fakes(errors, len(starts), n, *_interval(errors, n, target),
                  _false_alarms(errors, starts, length, target), min(target, 1 - 2 / (n + 1)))


def analyze(sales: pd.DataFrame, promo: Promo, other_promos=(), unusual_days=(),
            missing_as_zero: bool = False, confidence: float = 0.90) -> Result:
    """Judge one promotion for one product.

    other_promos: (start, end) pairs of other promotions on this product.
    unusual_days: holidays, stockouts, closures; never treated as normal days.
    """
    start, end = _dates([promo.start, promo.end])
    if end < start:
        raise ValueError("Promotion ends before it starts.")
    if promo.unit_cost < 0 or promo.fixed_cost < 0 or promo.post_days < 0:
        raise ValueError("Costs and post_days cannot be negative.")
    if not 0.5 <= confidence < 1:
        raise ValueError("confidence must be between 0.5 and 1.")

    day = prepare(sales, missing_as_zero)
    if start < day.index[0] or end > day.index[-1]:
        raise ValueError("The promotion is outside the dates in the file.")
    y = day["units"].to_numpy(float)
    warnings: list[str] = []

    post = promo.post_days
    after = pd.date_range(end + pd.Timedelta(days=1), periods=post)
    others = [tuple(_dates(p)) for p in other_promos]
    for o_start, o_end in others:
        if o_start <= end and o_end >= start:
            raise ValueError("Another promotion overlaps this one; their effects cannot be separated.")
        cut = int((after < o_start).sum())
        if o_start > end and cut < post:
            post = cut
            warnings.append(f"Another promotion starts soon after, so only {post} day(s) after were checked.")
    left = (day.index[-1] - end).days
    if left < post:
        post = left
        warnings.append(f"The file has only {post} day(s) after the promotion; a later sales dip may be missed.")

    # Days that are not "normal": every promotion plus its aftermath, and unusual days
    normal = np.ones(len(day), bool)
    for a, b in [(start, end), *others]:
        normal[(day.index >= a) & (day.index <= b + pd.Timedelta(days=promo.post_days))] = False
    odd = day.index.isin(_dates(unusual_days)) if len(unusual_days) else np.zeros(len(day), bool)
    normal &= ~odd
    clean = normal & np.isfinite(y)

    n_promo = (end - start).days + 1
    length = n_promo + post
    s0 = day.index.get_loc(start)
    window = slice(s0, s0 + length)

    def unknown(code, reason, **kw):
        return Result(UNKNOWN, [reason], warnings, code=code, **kw)

    if np.isnan(y[window]).any():
        return unknown("missing_days", "Sales are missing for some days during or right after the promotion.")
    actual, base = _window_sums(y, clean, np.array([s0]), length)
    if np.isnan(base).any():
        return unknown("no_baseline", f"Not enough normal weeks before the promotion (need {MIN_BASELINE_WEEKS} in the last {LOOKBACK_WEEKS}).")
    u_promo, u_after = actual[0, :n_promo].sum(), actual[0, n_promo:].sum()
    b_promo, b_after = base[0, :n_promo].sum(), base[0, n_promo:].sum()

    # Prices
    reg, pp = promo.regular_price, promo.promo_price
    if reg is None:
        before = clean & (np.arange(len(y)) < s0) & (y > 0)
        prices = (day["revenue"] / day["units"].where(day["units"] > 0))[before].dropna()
        if prices.empty:
            raise ValueError("No regular price: add a price column or set regular_price.")
        reg = float(prices.tail(BASELINE_WEEKS * 7).median())
    if pp is None:
        pp = float(day["revenue"].iloc[s0:s0 + n_promo].sum(min_count=1) / u_promo) if u_promo else np.nan
        if not np.isfinite(pp):
            raise ValueError("No promotion price: add a price column or set promo_price.")
    m_reg, m_promo = reg - promo.unit_cost, pp - promo.unit_cost
    if m_reg <= 0:
        raise ValueError("The regular price does not cover the unit cost, so normal sales already lose money.")
    if pp >= reg:
        warnings.append("The promotion price is not below the regular price. Check the prices.")

    # Profit of what happened, minus profit of what would have happened
    earned = u_promo * m_promo + u_after * m_reg - promo.fixed_cost
    b_all = b_promo + b_after
    lift = u_promo / b_promo - 1 if b_promo else None
    be = ((b_promo * m_reg + promo.fixed_cost) / m_promo / b_promo - 1) if m_promo > 0 and b_promo else None
    facts = dict(units_promo=float(u_promo), baseline_promo=float(b_promo), sales_lift=lift,
                 units_after=float(u_after), baseline_after=float(b_after), regular_price=reg,
                 promo_price=pp, profit=float(earned - b_all * m_reg), breakeven_lift=be,
                 baseline_daily={d.date().isoformat(): float(v) for d, v in zip(day.index[window], base[0])})
    if b_all < MIN_BASELINE_UNITS:
        return unknown("low_volume", "Normal sales are too low to separate a real effect from chance.", **facts)

    # Range for the promotion days alone, then for promotion plus aftermath
    during = _fakes(y, clean, n_promo, confidence)
    full = _fakes(y, clean, length, confidence) if post else during
    facts.update(fake_promos=during.count, fake_promos_independent=during.independent)
    if during.independent < MIN_FAKE_PROMOS:
        return unknown("short_history", f"Only {during.independent} separate no-promotion periods to test on; at least {MIN_FAKE_PROMOS} are needed. "
                       "Add more sales history.", **facts)
    earned_during = u_promo * m_promo - promo.fixed_cost
    d_low, d_high = (float(earned_during - b_promo * np.exp(e) * m_reg) for e in (during.hi, during.lo))
    facts.update(
        profit_during=float(earned_during - b_promo * m_reg), profit_during_low=d_low, profit_during_high=d_high,
        fake_lifts=[float(v) for v in np.expm1(during.errors)],
        fake_looked_up=float((during.errors > 0).mean()),
        fake_beat_real=float((during.errors >= _log_ratio(u_promo, b_promo)).mean()),
        false_alarm_rate=during.false_alarms, confidence=during.confidence)
    has_full = full.independent >= MIN_FAKE_PROMOS
    if has_full:
        p_low, p_high = (float(earned - b_all * np.exp(e) * m_reg) for e in (full.hi, full.lo))
        facts.update(profit_low=p_low, profit_high=p_high, confidence=min(during.confidence, full.confidence))
        if m_promo > 0 and b_promo:
            need = (b_all * np.exp(full.hi) * m_reg + promo.fixed_cost - u_after * m_reg) / m_promo
            facts["lift_to_prove_win"] = float(need / b_promo - 1)

    if odd[window].any():
        return unknown("unusual", "The promotion overlaps a holiday or other unusual day, so its effect cannot be separated.", **facts)
    rates = [f.false_alarms for f in (during, full) if f.false_alarms is not None]
    if rates and max(rates) > MAX_FALSE_ALARM:
        return unknown("distrusted", f"The method found an effect in {max(rates):.0%} of fake promotions, where there was none. "
                       "It cannot be trusted on this data.", **facts)

    # Stock-up buying can only make the result worse, so a loss that is already
    # clear on the promotion days stands. A win must also survive the aftermath.
    code = ""
    if d_high < 0 and facts["profit"] < 0:
        verdict, why = LOST, "The loss is already clear on the promotion days."
    elif has_full and p_high < 0:
        verdict, why = LOST, "Counting the days after, even the high end of the profit range is below zero."
    elif has_full and p_low > 0 and d_low > 0:
        verdict, why = MADE, "Even the low end of the profit range is above zero, counting the days after."
    elif not has_full:
        code = "no_after"
        verdict, why = UNKNOWN, "No clear loss on the promotion days, and too little history to check the days after."
    else:
        code = "range"
        verdict, why = UNKNOWN, "The profit range includes both a gain and a loss."
    return Result(verdict, [why], warnings, code=code, **facts)
