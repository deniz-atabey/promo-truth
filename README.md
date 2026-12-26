# Promo Truth

**Sales went up during the promotion. Did profit?**

Give it daily sales, the promotion dates and the unit cost. It answers **MADE MONEY**, **LOST MONEY** or **CAN'T TELL**, with a profit range.

![The app judging a real milk promotion](docs/app.png)

![Sales in 869 ordinary weeks compared with normal](docs/fake_promos.png)

## The fake-promotion test

Before judging your promotion, the tool runs the same calculation on every stretch of normal days, when there was no promotion. Any effect it finds there is its own error. Those errors set the width of the profit range. If the fake promotions raise too many false alarms, the tool gives no verdict.

## Run it

```bash
pip install -r requirements.txt
streamlit run app.py
```

Upload a CSV or Excel export, check the columns, pick one of the price cuts the app finds, and enter the unit cost. The result can be downloaded as a PDF or as an Excel file with live formulas. Uploaded files stay in memory and the app does not save them.

When the answer is CAN'T TELL, the app lists what would settle it.

The app opens on a **real** milk promotion (with an assumed margin) and includes a **simulated** win. The same engine runs from the command line:

```bash
python -m promo_truth data/sample/simulated_loss.csv --start 2025-12-08 --end 2025-12-14 --cost 70
```

| Column | Required | Notes |
|---|---|---|
| `date` | yes | one row per sale or per day |
| `units` | yes | returns handled separately |
| `price` | no | otherwise use `--regular-price` and `--promo-price` |
| `sku` | no | one product is judged at a time |

The app also accepts total sales instead of a unit price, other column names, and comma decimals. On the command line, use `--unusual` for holidays and stockouts, `--other-promo` for other promotions, and `--missing-as-zero` if days without sales are left out of your export. Use the same VAT basis for prices and costs.

## How the verdict is reached

1. **Baseline:** average sales for the same weekday over the 6 most recent normal weeks (searching back up to 13).
2. **Profit effect:** profit earned minus the profit normal sales would have made, including the 7 days after the promotion and any fixed cost.
3. **Range:** from the fake promotions (90% target).
4. **Verdict:** a loss that is clear on the promotion days stands, because stock-up buying can only make it worse. A win must also survive the days after.

## Tested on real grocery sales

One year of purchases by 2,469 households ([The Complete Journey](https://github.com/bradleyboehmke/completejourney), 84.51°, CC0). 66 products sold often enough to test.

**Fake promotions: ordinary weeks with no price cut above 5%**

| | |
|---|---|
| Fake promotions tested | 869, on 54 products |
| Sales looked 20%+ above normal | 25% |
| Sales looked 20%+ above the previous week | 29% |
| Had enough history for a verdict | 294, on 30 products |
| **Tool wrongly gave a verdict** | **8.8%** (target 10%; 95% interval 6-12%) |

Each week was judged using only earlier sales.

**Real price cuts.** Of 278 price cuts, 103 had enough normal weeks for a baseline. Sales rose in 90% of those, by a median of 72%. The data has no product cost, so margins had to be assumed:

| Assumed margin | LOST MONEY | MADE MONEY | CAN'T TELL |
|---|---|---|---|
| 20% | 46 | 0 | 232 |
| 30% | 33 | 0 | 245 |
| 40% | 26 | 0 | 252 |

Read this with care:

- It does **not** show what share of promotions lose money. Most could not be judged, and a loss needs less history to prove than a win.
- Many of the losses are milk, bananas and vegetables. Stores often discount these on purpose to bring shoppers in, and that benefit is not measured here.
- The households are a sample of shoppers, so sales are noisier than a store's full data.
- The first version required 4 normal weeks in the last 6 and could judge few of these price cuts. The search was widened to 13 weeks after seeing that, then every test was run again. The error rate was 8.9% before and 8.8% after.

Steps to reproduce are at the top of `validation/real_data.py`.

## Accuracy on simulated promotions

300 runs per row. Regular price 100, cost 70, discount 15%, so sales must double to break even. Reproduce with `python -m validation.simulate`.

| Scenario | Sales looked up | Right | Wrong | Can't tell |
|---|---|---|---|---|
| Lift 0% | 68% | 100% | 0% | 0% |
| Lift 40% | 100% | 93% | 0% | 7% |
| Lift 80% | 100% | 11% | 1% | 88% |
| Lift 100% (break-even) | 100% | 3% | 2% | 95% |
| Lift 130% | 100% | 30% | 0% | 70% |
| Lift 200% | 100% | 92% | 0% | 8% |
| Lift 40%, noisy | 100% | 43% | 0% | 57% |
| Lift 200%, noisy | 100% | 43% | 0% | 57% |
| Lift 130%, half borrowed from next week | 100% | 81% | 0% | 19% |
| Lift 200%, sales doubling yearly | 100% | 93% | 0% | 7% |
| Lift 40%, slow seller (5/day) | 98% | 29% | 0% | 71% |
| Lift 200%, 5 months of history | 100% | 0% | 0% | 100% |
| STRESS lift 80%, unreported +40% event | 100% | 1% | 51% | 48% |

"Sales looked up" is what a simple before/after check would report.

## What it cannot do

- **Unreported events.** If something else raised sales in the same week and you do not list it, the verdict can be wrong. In the stress row above it was wrong about half the time.
- **Other products.** It does not measure sales taken from, or added to, other products.
- **Later loyalty.** Repeat purchases after the checked days are not counted. A loss could be a deliberate investment.
- **Stockouts.** Sales lost to empty shelves are invisible unless you list the days.
- **Frequent promotions.** If a product is almost always on offer, there is no normal level to compare with.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```
