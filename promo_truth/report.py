"""Excel and PDF versions of a result."""
from __future__ import annotations

import io
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from fpdf import FPDF
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.properties import PageSetupProperties

from .engine import LOST, MADE, Promo, Result

COLORS = {MADE: "#0B7A3B", LOST: "#B3261E"}
NEUTRAL = "#5B5B57"
LIMITS = ("Not measured: effects on other products, shoppers who came for the offer and bought something else, and repeat "
          "purchases later. An event nobody reported in the same week can make the verdict wrong.")


def pct(v):
    return "not available" if v is None else f"{v:+.0%}"


def money(v, cur=""):
    return "not available" if v is None else f"{'-' if v < 0 else '+'}{cur}{abs(v):,.0f}"


def headline(r: Result) -> str:
    if r.sales_lift is None:
        return r.reasons[0]
    moved = f"Sales {'rose' if r.sales_lift >= 0 else 'fell'} {abs(r.sales_lift):.0%}."
    if r.breakeven_lift is None:
        return f"{moved} The promotion price does not cover the unit cost, so no increase could break even."
    return f"{moved} Break-even needed {r.breakeven_lift:+.0%}."


def rows(r: Result, promo: Promo, cur="") -> list[tuple[str, str]]:
    out = [("Promotion", f"{promo.start} to {promo.end}"), ("Unit cost", f"{cur}{promo.unit_cost:,.2f}")]
    if r.regular_price is not None:
        out.append(("Price", f"{cur}{r.regular_price:,.2f} regular, {cur}{r.promo_price:,.2f} in the promotion"))
    if promo.fixed_cost:
        out.append(("Fixed cost", f"{cur}{promo.fixed_cost:,.0f}"))
    if r.sales_lift is not None:
        out += [("Units in the promotion", f"{r.units_promo:,.0f}, against {r.baseline_promo:,.0f} normally"),
                ("Units in the days after", f"{r.units_after:,.0f}, against {r.baseline_after:,.0f} normally")]
    if r.profit_during is not None:
        out.append(("Profit effect, promotion days", f"{money(r.profit_during, cur)} (range {money(r.profit_during_low, cur)} to {money(r.profit_during_high, cur)})"))
    if r.profit is not None:
        rng = f" (range {money(r.profit_low, cur)} to {money(r.profit_high, cur)})" if r.profit_low is not None else ", no range: too little history"
        out.append(("Profit effect, with days after", money(r.profit, cur) + rng))
    if r.fake_looked_up is not None:
        out.append(("Fake promotions tested", f"{r.fake_promos:,}; {r.fake_beat_real:.0%} had a lift as large as this one"))
    if r.confidence is not None:
        out.append(("Confidence level of ranges", f"{r.confidence:.0%}"))
    return out


def _safe(v):
    """Text from a user's file must never run as a formula."""
    return "'" + v if isinstance(v, str) and v[:1] in "=+-@\t\r" else v


def to_excel(r: Result, promo: Promo, sales: pd.DataFrame, product: str, steps: list[str], cur="") -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Result"
    bold, note = Font(bold=True), Font(color="666666", italic=True)
    ws["A1"], ws["A1"].font = "Promo Truth", Font(bold=True, size=16)
    ws["A2"] = _safe(product)
    ws["A3"] = r.verdict
    ws["A3"].font = Font(bold=True, size=14, color="FFFFFF")
    ws["A3"].fill = PatternFill("solid", fgColor=COLORS.get(r.verdict, NEUTRAL)[1:])
    ws["A4"] = " ".join(r.reasons)
    n = 6
    if r.sales_lift is not None:
        ws.cell(n, 1, "Profit calculation").font = bold
        ws.cell(n, 3, "Blue cells can be changed; the rest recalculates.").font = note
        blue = Font(color="0000FF")
        inputs = [("Regular price", r.regular_price, "#,##0.00"), ("Promotion price", r.promo_price, "#,##0.00"),
                  ("Unit cost", promo.unit_cost, "#,##0.00"), ("Fixed cost", promo.fixed_cost, "#,##0"),
                  ("Units sold in the promotion", r.units_promo, "#,##0"), ("Normal units, same days", r.baseline_promo, "#,##0"),
                  ("Units sold in the days after", r.units_after, "#,##0"), ("Normal units, days after", r.baseline_after, "#,##0")]
        for i, (k, v, f) in enumerate(inputs, n + 1):
            ws.cell(i, 1, k)
            c = ws.cell(i, 2, v)
            c.number_format, c.font = f, blue
        b = {k: f"B{i}" for i, k in enumerate(["reg", "pro", "cost", "fix", "u", "nu", "a", "na"], n + 1)}
        m = n + 10
        signed = "+#,##0;-#,##0;0"
        for i, (k, v, f) in enumerate([
            ("Sales lift", f"={b['u']}/{b['nu']}-1", "0%"),
            ("Lift needed to break even", f'=IF({b["pro"]}>{b["cost"]},({b["nu"]}*({b["reg"]}-{b["cost"]})+{b["fix"]})/({b["pro"]}-{b["cost"]})/{b["nu"]}-1,"Impossible at this price")', "0%"),
            ("Profit effect, promotion days", f"={b['u']}*({b['pro']}-{b['cost']})-{b['fix']}-{b['nu']}*({b['reg']}-{b['cost']})", signed),
            ("Profit effect, with days after", f"=B{m + 2}+({b['a']}-{b['na']})*({b['reg']}-{b['cost']})", signed)], m):
            ws.cell(i, 1, k).font = bold
            ws.cell(i, 2, v).number_format = f
        n = m + 5
        ws.cell(n, 1, "From the fake-promotion test (fixed values)").font = bold
        for k, v, f in [("Promotion days: low", r.profit_during_low, signed), ("Promotion days: high", r.profit_during_high, signed),
                        ("With days after: low", r.profit_low, signed), ("With days after: high", r.profit_high, signed),
                        ("Confidence level", r.confidence, "0%"), ("False alarm rate", r.false_alarm_rate, "0%"),
                        ("Fake promotions tested", r.fake_promos, "#,##0")]:
            n += 1
            ws.cell(n, 1, k)
            c = ws.cell(n, 2, "not available" if v is None else v)
            c.number_format, c.alignment = f, Alignment(horizontal="right")
        n += 2
    for title, items in (("Next steps", steps), ("Notes", r.warnings), ("Limits", [LIMITS])):
        if items:
            ws.cell(n, 1, title).font = bold
            for t in items:
                n += 1
                ws.merge_cells(start_row=n, start_column=1, end_row=n, end_column=3)
                ws.cell(n, 1, t).alignment = Alignment(wrap_text=True, vertical="top")
                ws.row_dimensions[n].height = 15 * (len(t) // 95 + 1)
            n += 2
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width, ws.column_dimensions["C"].width = 44, 24, 48
    ws.sheet_view.showGridLines = False
    ws.page_setup.fitToHeight, ws.sheet_properties.pageSetUpPr = 0, PageSetupProperties(fitToPage=True)

    d = wb.create_sheet("Daily sales")
    d.append(["Date", "Units", "Normal units"])
    for day, u in sales.groupby("date")["units"].sum().items():
        d.append([day.date(), float(u), r.baseline_daily.get(day.date().isoformat())])
    f = wb.create_sheet("Fake promotions")
    f.append(["Lift found where there was no promotion"])
    for v in r.fake_lifts:
        f.append([v])
        f.cell(f.max_row, 1).number_format = "0%"
    for s, w in ((d, 14), (f, 42)):
        s.freeze_panes = "A2"
        for c in s[1]:
            c.font = bold
            s.column_dimensions[c.column_letter].width = w
    for c in d["C"][1:]:
        c.number_format = "0.0"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def chart_png(r: Result, promo: Promo, sales: pd.DataFrame) -> bytes:
    day = sales.groupby("date")["units"].sum().asfreq("D")
    a, b = pd.Timestamp(promo.start), pd.Timestamp(promo.end)
    day = day[a - pd.Timedelta(days=56): b + pd.Timedelta(days=28)]
    fig, ax = plt.subplots(figsize=(7.4, 2.7), dpi=200)
    ax.axvspan(a - pd.Timedelta(hours=12), b + pd.Timedelta(hours=12), color="#E6EEF9", lw=0)
    ax.plot(day.index, day, color="#257DE0", lw=1.8, label="Units sold")
    if r.baseline_daily:
        base = pd.Series(r.baseline_daily)
        ax.plot(pd.to_datetime(base.index), base, color="#333333", lw=1.8, ls=(0, (4, 2)), label="Normal sales")
    ax.set_ylim(0, day.max() * 1.2)
    ax.text(a + (b - a) / 2, day.max() * 1.19, "Promotion", ha="center", va="top", fontsize=8, color="#555555")
    ax.legend(frameon=False, fontsize=8, loc="upper left", ncols=2, bbox_to_anchor=(0, 1.16))
    ax.xaxis.set_major_formatter(matplotlib.dates.ConciseDateFormatter(ax.xaxis.get_major_locator()))
    ax.tick_params(labelsize=8, colors="#555555", length=0)
    ax.grid(axis="y", color="#E5E5E5", lw=.6)
    for s in ax.spines.values():
        s.set_visible(False)
    buf = io.BytesIO()
    fig.savefig(buf, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def to_pdf(r: Result, promo: Promo, sales: pd.DataFrame, product: str, steps: list[str], cur="") -> bytes:
    fonts = Path(matplotlib.get_data_path()) / "fonts/ttf"
    p = FPDF(format="A4")
    p.set_margins(18, 16)
    p.set_auto_page_break(True, 14)
    p.add_font("D", "", str(fonts / "DejaVuSans.ttf"))
    p.add_font("D", "B", str(fonts / "DejaVuSans-Bold.ttf"))
    p.set_title("Promo Truth report")
    p.add_page()

    def text(t, size=10, style="", color=(30, 30, 30), h=5.5, gap=0):
        p.set_font("D", style, size)
        p.set_text_color(*color)
        p.multi_cell(0, h, t, align="L", new_x="LMARGIN", new_y="NEXT")
        p.ln(gap)

    text("Did the promotion make money?", 17, "B", h=9)
    text(product, 10, color=(90, 90, 90), gap=3)
    c = COLORS.get(r.verdict, NEUTRAL)
    p.set_fill_color(*(int(c[i:i + 2], 16) for i in (1, 3, 5)))
    p.set_text_color(255)
    p.set_font("D", "B", 15)
    p.cell(0, 13, f"  {r.verdict}", fill=True, new_x="LMARGIN", new_y="NEXT")
    p.ln(3)
    head = headline(r)
    text(head, 11, "B", h=6)
    if head != r.reasons[0]:
        text(" ".join(r.reasons), 10)
    p.ln(3)
    p.image(chart_png(r, promo, sales), w=174)
    p.ln(3)
    for k, v in rows(r, promo, cur):
        p.set_font("D", "", 9)
        p.set_text_color(90)
        p.cell(66, 6.2, k)
        p.set_text_color(30)
        p.multi_cell(0, 6.2, v, align="L", new_x="LMARGIN", new_y="NEXT")
    for title, items in (("Next steps", steps), ("Notes", r.warnings), ("Limits", [LIMITS])):
        if items:
            p.ln(3)
            text(title, 10, "B")
            for t in items:
                text(t, 9, h=5)
    return bytes(p.output())
