import io

import pandas as pd
import pytest
from openpyxl import load_workbook

from promo_truth import Promo, analyze
from promo_truth.loader import (build_sales, find_price_cuts, guess_columns, guess_date_order, guess_decimal,
                                missing_days, parse_dates, parse_numbers, read_table)
from promo_truth.report import to_excel, to_pdf
from tests.test_engine import E, S, flat


def test_turkish_export():
    raw = read_table("Tarih;Ürün;Adet;Birim Fiyat\n13.10.2025;Süt;1.200;12,50\n14.10.2025;Süt;3;12,50\n".encode("cp1254"), "a.csv")
    g = guess_columns(raw)
    assert g["date"] == "Tarih" and g["units"] == "Adet" and g["price"] == "Birim Fiyat" and g["sku"] == "Ürün"
    assert guess_decimal(raw["Birim Fiyat"]) == ","
    s, notes = build_sales(raw, g | {"revenue": None}, guess_date_order(raw["Tarih"]), ",")
    assert s["units"].tolist() == [1200, 3] and s["price"].iloc[0] == 12.5 and not notes
    assert s["date"].iloc[0] == pd.Timestamp("2025-10-13")


def test_ambiguous_dates_are_not_guessed():
    s = pd.Series(["03/04/2025", "05/06/2025"])
    assert guess_date_order(s) is None
    assert parse_dates(s, "day first").iloc[0] == pd.Timestamp("2025-04-03")
    assert parse_dates(s, "month first").iloc[0] == pd.Timestamp("2025-03-04")


def test_date_formats():
    s = pd.Series(["2025-10-06T23:59:00+03:00", "2025-10-06 10:15:00 +0300", "6 Oct 2025", "06.10.25", "nonsense", None])
    out = parse_dates(s, "day first")
    assert (out[:4] == pd.Timestamp("2025-10-06")).all() and out[4:].isna().all()


def test_numbers():
    assert parse_numbers(pd.Series(["$1,234.50", "(5)", "-2", "x"])).tolist()[:3] == [1234.5, -5, -2]


def test_price_from_revenue_and_returns_reported():
    raw = pd.DataFrame({"d": ["2025-10-06"] * 2, "q": ["4", "-1"], "r": ["100", "-25"]})
    s, notes = build_sales(raw, {"date": "d", "units": "q", "revenue": "r"})
    assert s["price"].tolist() == [25] and "1 return" in notes[0]


def test_unreadable_file_is_refused():
    raw = pd.DataFrame({"d": ["abc", "2025-10-06"], "q": ["4", "1"]})
    with pytest.raises(ValueError, match="1 of 2"):
        build_sales(raw, {"date": "d", "units": "q"})


def test_excel_keeps_decimals():
    b = io.BytesIO()
    pd.DataFrame({"date": pd.to_datetime(["2025-10-06", "2025-10-07"]), "units": [2, 3], "price": [12.5, 10]}).to_excel(b, index=False)
    raw = read_table(b.getvalue(), "a.xlsx")
    s, _ = build_sales(raw, guess_columns(raw), decimal=",")
    assert s["price"].tolist() == [12.5, 10] and s["date"].iloc[0] == pd.Timestamp("2025-10-06")


def test_price_cut_is_found():
    c = find_price_cuts(flat(30))
    assert len(c) == 1 and str(c.at[0, "start"].date()) == S and str(c.at[0, "end"].date()) == E
    assert c.at[0, "discount"] == pytest.approx(.15)


def test_missing_days():
    df = flat()
    assert missing_days(df) == 0 and missing_days(df.drop(index=[5, 6])) == 2


def test_reports():
    df, promo = flat(30), Promo(S, E, 70)
    r = analyze(df, promo)
    x = to_excel(r, promo, df, "=HYPERLINK(1)", [])
    ws = load_workbook(io.BytesIO(x))["Result"]
    assert ws["A2"].data_type == "s" and any(str(c.value).startswith("=B") for c in ws["B"])
    assert to_pdf(r, promo, df, "Süt ışığı 1 lt", ["step"]).startswith(b"%PDF")
