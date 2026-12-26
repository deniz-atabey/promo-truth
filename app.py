"""Promo Truth: did the promotion make money?"""
import re
from pathlib import Path

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st

from promo_truth import LOST, MADE, Promo, analyze
from promo_truth.advice import next_steps
from promo_truth.loader import (ORDERS, build_sales, find_price_cuts, guess_columns, guess_date_order,
                                guess_decimal, missing_days, read_table)
from promo_truth.report import LIMITS, headline, money, rows, to_excel, to_pdf

st.set_page_config(page_title="Promo Truth", page_icon=":material/sell:", layout="wide")

BLUE, INK, GREY = "#257DE0", "#333333", "#C3C2B7"
SAMPLES = {
    "Milk, real grocery sales": dict(
        file="real_milk_2017.csv", start="2017-04-17", end="2017-04-23", margin=.30,
        unusual=[("2017-04-10", "2017-04-16", "Easter week"), ("2017-05-22", "2017-05-29", "Memorial Day"),
                 ("2017-07-01", "2017-07-04", "Independence Day"), ("2017-09-02", "2017-09-04", "Labor Day"),
                 ("2017-11-20", "2017-11-26", "Thanksgiving"), ("2017-12-18", "2017-12-31", "Christmas")],
        note="Real 2017 purchases of one milk product by 2,469 households (The Complete Journey, 84.51°, CC0). "
             "The data has no cost, so a 30% margin is **assumed**. The verdict is the same at 20% and 40%."),
    "Clear win, simulated": dict(file="simulated_win.csv", start="2025-12-08", end="2025-12-14", cost=70.0, unusual=[],
                                 note="**Simulated** sales, made to show a promotion that pays off."),
}


@st.cache_data(show_spinner=False, max_entries=8)
def table(data, name):
    return read_table(data, name)


@st.cache_data(show_spinner="Testing fake promotions...", max_entries=32)
def judge(sales, promo, others, unusual, zero):
    return analyze(sales, promo, others, unusual, zero)


@st.cache_data(show_spinner=False, max_entries=8)
def reports(sales, promo, product, cur, _r, _steps, key):
    return to_pdf(_r, promo, sales, product, _steps, cur), to_excel(_r, promo, sales, product, _steps, cur)


def md(t):
    """Text from a file or with a currency sign must not be read as Markdown."""
    return re.sub(r"([\\`*_{}\[\]<>#$~|:])", r"\\\1", str(t))


def stop(msg):
    st.info(msg, icon=":material/arrow_back:")
    st.stop()


def ranges(frame):
    """Complete rows of an editable date table; an empty end means one day."""
    out = []
    for a, b in zip(pd.to_datetime(frame["From"]), pd.to_datetime(frame["To"])):
        if pd.notna(a):
            out.append((a, a if pd.isna(b) else b))
    if any(b < a for a, b in out):
        st.error("A date range ends before it starts.")
        st.stop()
    return out


def date_table(data, key):
    col = lambda label: st.column_config.DateColumn(label, format="YYYY-MM-DD")
    return st.data_editor(data, num_rows="dynamic", hide_index=True, key=key, width="stretch",
                          column_config={"From": col("From"), "To": col("To")})


def frame(items, extra=None):
    d = pd.DataFrame(items, columns=["From", "To"] + ([extra] if extra else []))
    d["From"], d["To"] = pd.to_datetime(d["From"]), pd.to_datetime(d["To"])
    return d


st.title("Did your promotion make money?")
st.markdown("Sales often go up in a promotion. Profit often does not. Promo Truth compares the two, then tests itself "
            "on promotions that never happened to see how far it can be trusted.")

# ---------------------------------------------------------------- inputs
with st.sidebar:
    st.header("1. Sales data")
    source = st.radio("Data", ["Upload my file", *SAMPLES], index=1, label_visibility="collapsed")
    sample = SAMPLES.get(source)
    notes = []
    if sample:
        path = Path(__file__).parent / "data/sample" / sample["file"]
        sales, notes = build_sales(table(path.read_bytes(), path.name), {"date": "date", "units": "units", "price": "price"})
        product, key = source, source
    else:
        up = st.file_uploader("CSV or Excel, one row per sale or per day", type=["csv", "txt", "xlsx"])
        st.caption("The file is processed in memory for this session. The app does not save it.")
        if up is None:
            sales = None
        else:
            try:
                raw = table(up.getvalue(), up.name)
                g = guess_columns(raw)
                opts = [None, *raw.columns]
                pick = lambda label, f, **k: st.selectbox(label, opts, opts.index(g[f]), key=f"{up.file_id}-{f}",
                                                          format_func=lambda c: "Not in the file" if c is None else c, **k)
                with st.expander("Columns", expanded=True):
                    cols = {"date": pick("Date", "date"), "units": pick("Units sold", "units"),
                            "price": pick("Price per unit", "price")}
                    cols["revenue"] = None if cols["price"] else pick("Total sales amount", "revenue", help="Used to work out the price per unit.")
                    cols["sku"] = pick("Product", "sku", help="Leave empty if the file holds one product.")
                    order, dec = "day first", "."
                    if cols["date"]:
                        guess = guess_date_order(raw[cols["date"]])
                        if guess is None:
                            order = st.radio("Is 03/04 the 3rd of April or March 4th?", ORDERS, index=None,
                                             format_func={"day first": "3 April (day first)", "month first": "March 4 (month first)"}.get)
                        else:
                            order = guess
                    nums = [cols[c] for c in ("price", "revenue", "units") if cols[c]]
                    if nums and not raw.attrs.get("excel") and any(raw[c].astype("string").str.contains(r",|^\d{1,3}\.\d{3}$", na=False).any() for c in nums):
                        gd = "," if any(guess_decimal(raw[c]) == "," for c in nums) else "."
                        dec = st.radio("Decimal mark", [".", ","], index=[".", ","].index(gd), horizontal=True,
                                       format_func={".": "1,234.50", ",": "1.234,50"}.get)
                if order is None:
                    stop("Choose how to read the dates in the panel on the left.")
                if not cols["date"] or not cols["units"]:
                    stop("Choose the date and units columns in the panel on the left.")
                sales, notes = build_sales(raw, cols, order, dec)
            except ValueError as e:
                st.error(str(e))
                st.stop()
            product, key = up.name, up.file_id
            if "sku" in sales:
                top = sales.groupby("sku")["units"].sum().sort_values(ascending=False).index.tolist()
                if not top:
                    st.error("The product column is empty.")
                    st.stop()
                product = st.selectbox("Product to judge", top, help="Sorted by units sold.")
                sales, key = sales[sales["sku"] == product].drop(columns="sku"), f"{key}-{product}"

if sales is None:
    stop("Upload a file in the panel on the left, or choose an example there. On a phone, open the panel with the arrow at the top.")

first, last = sales["date"].min().date(), sales["date"].max().date()
cuts = find_price_cuts(sales)
with st.sidebar:
    st.caption(f"{first} to {last}, {sales['units'].sum():,.0f} units" + (f", {md(product)}" if not sample else ""))
    for n in notes:
        st.warning(n)
    gap = missing_days(sales)
    zero = bool(sample)
    if gap and not sample:
        zero = st.radio(f"{gap:,} day(s) are not in the file. What does that mean?", [True, False], index=None, key=f"gap-{key}",
                        format_func={True: "No sales on those days", False: "The data is missing"}.get)

    st.header("2. The promotion")
    chosen = None
    if sample:
        d0, d1 = pd.Timestamp(sample["start"]).date(), pd.Timestamp(sample["end"]).date()
    else:
        d0 = d1 = None
        if len(cuts):
            chosen = st.selectbox("Price cuts found in the file", [None, *cuts.index], key=f"cut-{key}",
                                  format_func=lambda i: "Enter dates myself" if i is None else
                                  f"{cuts.at[i, 'start']:%Y-%m-%d} to {cuts.at[i, 'end']:%Y-%m-%d}, {cuts.at[i, 'discount']:.0%} off")
            if chosen is not None:
                d0, d1 = cuts.at[chosen, "start"].date(), cuts.at[chosen, "end"].date()
    start = st.date_input("First day", d0, first, last, key=f"s-{key}-{chosen}", format="YYYY-MM-DD")
    end = st.date_input("Last day", d1, first, last, key=f"e-{key}-{chosen}", format="YYYY-MM-DD")
    has_price = "price" in sales and sales["price"].notna().any()
    typical = float(sales["price"].median()) if has_price else None
    default_cost = None if not sample else sample.get("cost") or round(typical * (1 - sample["margin"]), 2)
    cur = st.text_input("Currency symbol", "$" if sample else "", max_chars=4)
    cost = st.number_input("Cost per unit", 0.0, value=default_cost, step=None, key=f"c-{key}",
                           help="What you pay for one unit. Use the same tax basis as the price.")
    fixed = st.number_input("Other promotion costs", 0.0, value=0.0, key=f"f-{key}", help="Ads, flyers, displays. Leave at 0 if none.")
    with st.expander("Prices and days after", expanded=not has_price):
        hint = "From the file" if has_price else "Required"
        reg = st.number_input("Regular price", 0.01, value=None, placeholder=hint, key=f"r-{key}")
        pro = st.number_input("Promotion price", 0.01, value=None, placeholder=hint, key=f"p-{key}")
        post = st.number_input("Days to check afterwards", 0, 28, 7, key=f"post-{key}",
                               help="Shoppers who stock up buy less later. Use 0 only if this product cannot be stored.")

    st.header("3. Anything else going on?")
    clash = False
    if not sample:
        clash = st.radio("Did something else affect sales during the promotion or right after?", [True, False], index=None, key=f"clash-{key}-{chosen}",
                         format_func={True: "Yes: holiday, stockout, ad, press...", False: "No, not that I know of"}.get,
                         help="This matters. In our tests, an event nobody reported made the verdict wrong about half the time.")
    st.caption("Other promotions on this product")
    s_, e_ = (pd.Timestamp(start), pd.Timestamp(end)) if start and end else (pd.NaT, pd.NaT)
    rest = cuts if pd.isna(s_) else cuts[(cuts["end"] < s_) | (cuts["start"] > e_)]
    others = date_table(frame(list(zip(rest["start"], rest["end"]))), f"o-{key}-{start}-{end}")
    st.caption("Other unusual days: holidays, stockouts, closures")
    odd = date_table(frame(sample["unusual"] if sample else [], "What"), f"u-{key}")

if sample:
    st.caption(sample["note"])
todo = [t for ok, t in [(zero is not None, "say what the missing days mean"), (start and end, "set the promotion dates"),
                        (cost is not None, "enter the cost per unit"), (has_price or (reg and pro), "enter both prices"),
                        (clash is not None, "say whether anything else was going on")] if not ok]
if todo:
    stop("In the panel on the left: " + ", ".join(todo) + ".")

unusual = [str(d.date()) for a, b in ranges(odd) for d in pd.date_range(a, b)]
if clash:
    unusual += [str(d.date()) for d in pd.date_range(start, end)]
promo = Promo(str(start), str(end), cost, reg, pro, fixed, int(post))
try:
    r = judge(sales, promo, [(str(a.date()), str(b.date())) for a, b in ranges(others)], sorted(set(unusual)), zero)
except ValueError as e:
    st.error(str(e))
    st.stop()
steps = next_steps(r, promo, (end - start).days + 1)

# ---------------------------------------------------------------- result
box, icon = {MADE: (st.success, ":material/trending_up:"), LOST: (st.error, ":material/trending_down:")}.get(
    r.verdict, (st.warning, ":material/help:"))
head = headline(r)
box(f"## {r.verdict.capitalize()}\n{head}" + ("" if head == r.reasons[0] else f" {r.reasons[0]}"), icon=icon)

if r.sales_lift is not None:
    a, b, c = st.columns(3)
    a.metric("Change in sales", f"{r.sales_lift:+.0%}", border=True)
    b.metric("Needed to break even", "Impossible" if r.breakeven_lift is None else f"{r.breakeven_lift:+.0%}", border=True)
    c.metric("Profit effect, best estimate", money(r.profit, cur), border=True,
             help="Compared with no promotion, counting the days after.")
if steps:
    st.subheader("What would settle it")
    st.markdown("\n".join(f"- {s}" for s in steps))
for w in r.warnings:
    st.caption(f":material/info: {w}")

st.subheader("Sales around the promotion")
day = sales.groupby("date")["units"].sum().asfreq("D")
if zero:
    day = day.fillna(0)
a, b = pd.Timestamp(start), pd.Timestamp(end)
day = day[a - pd.Timedelta(days=56): b + pd.Timedelta(days=28)]
line = pd.concat([pd.DataFrame({"date": day.index, "units": day.to_numpy(), "series": "Units sold"}),
                  pd.DataFrame({"date": pd.to_datetime(list(r.baseline_daily)), "units": list(r.baseline_daily.values()), "series": "Normal sales"})])
x = alt.X("date:T", title=None, axis=alt.Axis(grid=False, format="%d %b", labelOverlap=True, tickCount=6))
band = alt.Chart(pd.DataFrame({"a": [a - pd.Timedelta(hours=12)], "b": [b + pd.Timedelta(hours=12)]})).mark_rect(color="#E6EEF9").encode(x=alt.X("a:T", title=None), x2="b:T")
dash = alt.condition(alt.datum.series == "Normal sales", alt.value([5, 3]), alt.value([1, 0]))
lines = alt.Chart(line).mark_line(strokeWidth=2, point=alt.OverlayMarkDef(size=70, opacity=0)).encode(
    x=x, y=alt.Y("units:Q", title="Units per day", scale=alt.Scale(zero=True)),
    color=alt.Color("series:N", title=None, scale=alt.Scale(domain=["Units sold", "Normal sales"], range=[BLUE, INK]), legend=alt.Legend(orient="top")),
    strokeDash=dash, tooltip=[alt.Tooltip("date:T", title="Date", format="%a %d %b %Y"), alt.Tooltip("series:N", title="Series"), alt.Tooltip("units:Q", title="Units", format=",.1f")])
st.altair_chart((band + lines).properties(height=300), width="stretch")
st.caption("The shaded days are the promotion. Normal sales are the average of the nearest normal weeks, by weekday.")

if r.fake_lifts:
    st.subheader("How far can this be trusted?")
    st.markdown(f"The same calculation was run on **{r.fake_promos:,} fake promotions**: ordinary days with no offer. "
                f"**{r.fake_beat_real:.0%}** of them showed a lift as large as this promotion.")
    f = pd.DataFrame({"lift": pd.Series(r.fake_lifts).clip(upper=max(3.0, (r.sales_lift or 0) * 1.1))})
    span = max(f["lift"].max(), r.sales_lift) - min(f["lift"].min(), r.sales_lift)
    step = next((s for s in (.02, .05, .1, .2, .25, .5, 1) if span / s <= 40), 2)
    lo = np.floor(f["lift"] / step + 1e-9) * step
    bins = lo.value_counts().rename_axis("lo").reset_index(name="n")
    bins["hi"], bins["zero"] = bins["lo"] + step, 0
    hist = alt.Chart(bins).mark_rect(color=GREY, stroke="#FFFFFF", strokeWidth=1.5).encode(
        x=alt.X("lo:Q", title="Change in sales", axis=alt.Axis(format="+.0%", grid=False, tickCount=8, labelOverlap=True)), x2="hi:Q",
        y=alt.Y("n:Q", title="Fake promotions"), y2="zero:Q",
        tooltip=[alt.Tooltip("lo:Q", title="From", format="+.0%"), alt.Tooltip("hi:Q", title="To", format="+.0%"), alt.Tooltip("n:Q", title="Fake promotions")])
    mark = pd.DataFrame({"v": [r.sales_lift], "t": ["Your promotion"]})
    rule = alt.Chart(mark).mark_rule(color=BLUE, strokeWidth=3).encode(x="v:Q")
    right = r.sales_lift < f["lift"].min() + span * .6
    label = alt.Chart(mark).mark_text(align="left" if right else "right", dx=7 if right else -7, y=8, fontSize=13, fontWeight="bold", color="#191919").encode(x="v:Q", text="t:N")
    st.altair_chart((hist + rule + label).properties(height=240), width="stretch")
    if r.false_alarm_rate is not None:
        st.caption(f"The tool gave a wrong verdict on {r.false_alarm_rate:.0%} of these fake promotions. Above 20% it refuses to judge.")

with st.expander("All numbers"):
    st.table(pd.DataFrame(rows(r, promo, md(cur)), columns=["", "Value"]).set_index(""))
st.info(LIMITS, icon=":material/visibility_off:")

pdf, xls = reports(sales, promo, str(product), cur, r, steps, (r.to_dict(), steps, unusual))
d1, d2, _ = st.columns([1, 1, 2])
d1.download_button("Download PDF", pdf, "promo_truth.pdf", "application/pdf", icon=":material/picture_as_pdf:", width="stretch")
d2.download_button("Download Excel", xls, "promo_truth.xlsx", icon=":material/table:", width="stretch")
