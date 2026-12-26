"""Turn a sales export into clean rows, and say what was left out."""
from __future__ import annotations

import csv
import io
import re

import numpy as np
import pandas as pd

HINTS = {
    "date": ["date", "tarih", "day", "created at", "paid at", "ordered"],
    "units": ["units", "quantity", "qty", "adet", "miktar", "sold"],
    "price": ["unit price", "price", "birim fiyat", "fiyat"],
    "revenue": ["revenue", "net sales", "sales value", "total sales", "amount", "ciro", "tutar"],
    "sku": ["sku", "product id", "product", "item", "asin", "barcode", "urun", "ürün", "stok kodu"],
}
DATE = re.compile(r"^\s*(\d{1,4})[./-](\d{1,2})[./-](\d{1,4})(?=$|[T\s,])")
ORDERS = ("day first", "month first")


def read_table(data: bytes, name: str) -> pd.DataFrame:
    """Every cell stays text, so nothing is silently reinterpreted."""
    if name.lower().endswith((".xlsx", ".xlsm")):
        df = pd.read_excel(io.BytesIO(data), dtype=object)
        df = df.map(lambda v: None if pd.isna(v) else str(v))
        df.attrs["excel"] = True
    else:
        utf16 = data[:2] in (b"\xff\xfe", b"\xfe\xff")     # only trust it with a byte-order mark
        for enc in (("utf-16",) if utf16 else ("utf-8-sig", "cp1254")):
            try:
                text = data.decode(enc)
                break
            except UnicodeError:
                continue
        else:
            raise ValueError("The file's text encoding could not be read. Save it as CSV UTF-8.")
        first = text.lstrip().splitlines()[0] if text.strip() else ""
        sep = max(",;\t|", key=lambda c: len(next(csv.reader([first], delimiter=c), [])))
        df = pd.read_csv(io.StringIO(text), sep=sep, dtype=str, keep_default_na=False)
        df = df.replace(r"^\s*$", None, regex=True)
    df = df.dropna(how="all")
    df.columns = [str(c).strip() for c in df.columns]
    if df.empty or len(df.columns) < 2:
        raise ValueError("The file needs a header row and at least two columns: date and units.")
    if df.columns.duplicated().any():
        raise ValueError("Two columns have the same name. Rename one of them.")
    return df


def guess_columns(df: pd.DataFrame) -> dict[str, str | None]:
    out, used = {}, set()
    low = {c: re.sub(r"[_\-]+", " ", c.lower()).strip() for c in df.columns}
    for field, hints in HINTS.items():
        found = next((c for h in hints for c in df.columns if c not in used and low[c] == h), None)
        found = found or next((c for h in hints for c in df.columns if c not in used and re.search(rf"\b{h}\b", low[c])), None)
        out[field] = found
        used.add(found)
    return out


def guess_date_order(s: pd.Series) -> str | None:
    """None when the dates read validly both ways, so a person must say."""
    m = s.dropna().astype(str).str.extract(DATE).dropna()
    if m.empty or (m[0].str.len() == 4).all():
        return "day first"           # year first or month names: the order does not matter
    a, b = m[0].astype(int), m[1].astype(int)
    if (a > 12).any():
        return "day first"
    if (b > 12).any():
        return "month first"
    return None


def parse_dates(s: pd.Series, order: str) -> pd.Series:
    text = s.astype("string")
    p = text.str.extract(DATE)
    year_first = p[0].str.len() == 4
    d, m = (1, 0) if order == "month first" else (0, 1)
    iso = p[0] + "-" + p[1] + "-" + p[2]
    year = p[2].where(p[2].str.len() == 4, "20" + p[2])
    out = pd.to_datetime(iso.where(year_first), format="%Y-%m-%d", errors="coerce")
    out = out.fillna(pd.to_datetime((year + "-" + p[m] + "-" + p[d]).where(~year_first.fillna(False)),
                                    format="%Y-%m-%d", errors="coerce"))
    rest = text.where(p[0].isna())     # e.g. "6 Oct 2025"
    if rest.notna().any():
        other = pd.to_datetime(rest.where(rest.str.contains("[A-Za-z]", na=False)), format="mixed", errors="coerce", utc=True)
        out = out.fillna(other.dt.tz_localize(None))
    return out.dt.normalize()


def guess_decimal(s: pd.Series) -> str:
    t = s.dropna().astype(str)
    if t.str.contains(r",\d{1,2}\D*$").any() and not t.str.contains(r"\.\d{1,2}\D*$").any():
        return ","
    return "."


def parse_numbers(s: pd.Series, decimal: str = ".") -> pd.Series:
    t = s.astype("string").str.replace("\u2212", "-").str.replace(r"[^\d,.\-()]", "", regex=True)
    neg = t.str.fullmatch(r"\(.*\)").fillna(False)
    t = t.str.strip("()").str.replace("." if decimal == "," else ",", "", regex=False)
    if decimal == ",":
        t = t.str.replace(",", ".", regex=False)
    n = pd.to_numeric(t, errors="coerce").astype(float)
    return n.where(~neg, -n)


def build_sales(raw: pd.DataFrame, columns: dict, order: str = "day first", decimal: str = "."):
    """Returns (rows with date, units, price, sku) and notes on what was left out."""
    if not columns.get("date") or not columns.get("units"):
        raise ValueError("Choose the date and units columns.")
    chosen = [c for c in columns.values() if c]
    if len(chosen) != len(set(chosen)):
        raise ValueError("The same column is chosen twice.")
    num = "." if raw.attrs.get("excel") else decimal
    out = pd.DataFrame({"date": parse_dates(raw[columns["date"]], order), "units": parse_numbers(raw[columns["units"]], num)})
    if columns.get("price"):
        out["price"] = parse_numbers(raw[columns["price"]], num)
    elif columns.get("revenue"):
        out["price"] = parse_numbers(raw[columns["revenue"]], num) / out["units"].where(out["units"] != 0)
    if columns.get("sku"):
        out["sku"] = raw[columns["sku"]].astype("string").str.strip()
    notes = []
    bad = out["date"].isna() | out["units"].isna()
    if bad.mean() > .05:
        ex = raw.loc[bad, [columns["date"], columns["units"]]].iloc[0].tolist()
        raise ValueError(f"{bad.sum():,} of {len(out):,} rows have an unreadable date or quantity, for example {ex}. "
                         "Check the columns, the date order and the decimal mark.")
    if bad.any():
        notes.append(f"{bad.sum():,} row(s) with an unreadable date or quantity were left out.")
    returns = ~bad & (out["units"] < 0)
    if returns.any():
        notes.append(f"{returns.sum():,} return row(s) with negative units were left out, so results are before returns.")
    out = out[~bad & ~returns]
    if out.empty:
        raise ValueError("No usable rows were found.")
    if "price" in out and out["price"].isna().any() and (out.loc[out["price"].isna(), "units"] > 0).any():
        n = int((out["price"].isna() & (out["units"] > 0)).sum())
        notes.append(f"{n:,} row(s) have no price. Check the regular and promotion prices below.")
    return out.reset_index(drop=True), notes


def missing_days(sales: pd.DataFrame) -> int:
    d = pd.DatetimeIndex(sales["date"].unique())
    return (d.max() - d.min()).days + 1 - len(d)


def find_price_cuts(sales: pd.DataFrame, below: float = .92) -> pd.DataFrame:
    """Runs of days priced under `below` of the usual price in the surrounding three months."""
    cols = ["start", "end", "discount"]
    if "price" not in sales or sales["price"].notna().sum() == 0:
        return pd.DataFrame(columns=cols)
    ok = sales[sales["price"].notna() & (sales["units"] > 0)]
    g = ok.assign(rev=ok["price"] * ok["units"]).groupby("date")[["units", "rev"]].sum().asfreq("D")
    price = g["rev"] / g["units"]
    ratio = price / price.rolling(91, center=True, min_periods=14).quantile(.75)
    rows, run = [], []
    for day, r in ratio.items():
        if np.isnan(r):
            continue                  # no sales that day: neither starts nor ends a run
        if r < below:
            if run and (day - run[-1][0]).days > 7:
                rows.append(run)
                run = []
            run.append((day, r))
        elif run:
            rows.append(run)
            run = []
    if run:
        rows.append(run)
    return pd.DataFrame([(r[0][0], r[-1][0], 1 - float(np.median([x[1] for x in r]))) for r in rows if len(r) >= 2], columns=cols)
