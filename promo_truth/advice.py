"""What to do when the answer is CAN'T TELL."""
from .engine import MIN_BASELINE_WEEKS, MIN_FAKE_PROMOS, Promo, Result


def next_steps(r: Result, promo: Promo, days: int) -> list[str]:
    need = MIN_FAKE_PROMOS - r.fake_promos_independent
    more = {
        "missing_days": ["Fill in the missing days, or confirm that a missing day means no sales."],
        "no_baseline": [f"The tool needs at least {MIN_BASELINE_WEEKS} normal weeks shortly before the promotion.",
                        "Add earlier sales, or remove days marked as promotions or unusual if they were in fact normal.",
                        "If the product is almost always on offer, it has no normal level to compare with."],
        "low_volume": ["Judge a group of similar products together, or a longer promotion."],
        "short_history": [f"Add sales history: about {max(1, round(need * days / 7))} more normal week(s) are needed.",
                          "Days before or after the promotion both count, as long as nothing unusual happened."],
        "no_after": ["Add more normal weeks of sales history. A win needs more history than a loss, because the days after must be checked too.",
                     "Or set the days checked afterwards to 0, if customers cannot stock up on this product."],
        "unusual": ["Judge the same offer in a week with no holiday, stockout or other event.",
                    "Sales history alone cannot separate two things that happened at the same time."],
        "distrusted": ["Sales of this product change in ways the method does not capture, such as strong seasons or fast growth.",
                       "Mark known unusual days, or test the offer in some stores and not in others."],
        "range": [],
    }.get(r.code, [])
    if r.code == "range":
        if r.lift_to_prove_win is not None and r.sales_lift is not None:
            more = [f"Sales rose {r.sales_lift:.0%}. With sales this variable, proving a win would have taken about {r.lift_to_prove_win:.0%}."]
        more += ["Repeat the offer, or run it for longer. More days average out the noise.",
                 "Or run it in some stores and not in others, and compare them."]
    return more
