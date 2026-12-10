# Golden reference derivations (v1.0.0)

Every expected value in `evaluation/dataset/v2/northwind-2026-11.json` is
produced by `finagentos/evaluation/golden.py` from the published synthetic
source constants with exact `Decimal` arithmetic in a 28-digit context. The
module imports no kernel, agent, fact pack or verifier. This table is the
reference book; `tests/integration/evaluation/test_golden_references.py`
compares every value with the authenticated kernel cell.

## Source constants (November 2026, integer EUR minor units)

| Account | Actual | Budget | Derivation |
|---|---:|---:|---|
| REV-SUB | 3,410,000 | 3,000,000 | 1100 × 31.00 ; 1000 × 30.00 |
| REV-SVC | 1,100,000 | 1,200,000 | fixed synthetic row |
| REV-LIC | 250,000 | 200,000 | fixed synthetic row |
| REV-PARTNER | 50,000 | 0 | fixed synthetic row |
| COGS-HOST | 126,500 | 100,000 | 2300 × 0.55 ; 2000 × 0.50 |
| COGS-SUPP | 930,000 | 1,000,000 | 480 × 20.00 − 300.00 ; 500 × 20.00 |
| OPX-PEOPLE | 4,200,000 | 4,000,000 | fixed synthetic row |
| OPX-MKT | 950,000 | 800,000 | fixed synthetic row |
| OPX-IT | 302,000 | 300,000 | fixed synthetic row |
| OPX-GA | 510,000 | 500,000 | fixed synthetic row |

## Reference book

| Key | Value |
|---|---|
| `period` | `2026-11` |
| `prior_period` | `2026-10` |
| `currency` | `EUR` |
| `revenue.actual` | `48100` |
| `revenue.budget` | `44000` |
| `revenue.variance` | `4100` |
| `revenue.pct` | `0.09318181818181818181818181818` |
| `cogs.actual` | `10565` |
| `cogs.budget` | `11000` |
| `cogs.variance` | `-435` |
| `cogs.pct` | `-0.03954545454545454545454545455` |
| `gross_profit.actual` | `37535` |
| `gross_profit.budget` | `33000` |
| `gross_profit.variance` | `4535` |
| `gross_profit.pct` | `0.1374242424242424242424242424` |
| `opex.actual` | `59620` |
| `opex.budget` | `56000` |
| `opex.variance` | `3620` |
| `opex.pct` | `0.06464285714285714285714285714` |
| `operating_result.actual` | `-22085` |
| `operating_result.budget` | `-23000` |
| `operating_result.variance` | `915` |
| `operating_result.pct` | `0.03978260869565217391304347826` |
| `gross_margin.actual` | `0.7803534303534303534303534304` |
| `gross_margin.budget` | `0.75` |
| `gross_margin.difference` | `0.0303534303534303534303534304` |
| `operating_margin.actual` | `-0.4591476091476091476091476091` |
| `operating_margin.budget` | `-0.5227272727272727272727272727` |
| `operating_margin.difference` | `0.0635796635796635796635796636` |
| `REV-SUB.actual` | `34100` |
| `REV-SUB.budget` | `30000` |
| `REV-SUB.variance` | `4100` |
| `REV-SUB.pct` | `0.1366666666666666666666666667` |
| `REV-SVC.actual` | `11000` |
| `REV-SVC.variance` | `-1000` |
| `REV-PARTNER.actual` | `500` |
| `REV-PARTNER.budget` | `0` |
| `REV-PARTNER.variance` | `500` |
| `COGS-SUPP.variance` | `-700` |
| `OPX-PEOPLE.actual` | `42000` |
| `OPX-PEOPLE.variance` | `2000` |
| `decomposition.REV-SUB.volume` | `3000` |
| `decomposition.REV-SUB.rate` | `1100` |
| `decomposition.REV-SUB.unexplained` | `0` |
| `contribution.REV-SUB` | `4100` |
| `contribution.REV-SVC` | `-1000` |
| `contribution.OPX-PEOPLE` | `-2000` |
| `contribution.COGS-HOST` | `-265` |
| `window.ytd.cogs.actual` | `116215` |
| `window.ytd.cogs.budget` | `121000` |
| `window.ytd.cogs.variance` | `-4785` |
| `window.qtd.cogs.actual` | `21130` |
| `window.qtd.cogs.budget` | `22000` |
| `window.qtd.cogs.variance` | `-870` |
| `compare.REV-SUB.current` | `34100` |
| `compare.REV-SUB.prior` | `34100` |
| `compare.REV-SUB.difference` | `0` |
| `data_quality.rows_read` | `303` |
| `data_quality.accepted` | `303` |
| `data_quality.warning` | `0` |
| `data_quality.blocked` | `0` |
| `data_quality.unavailable_count` | `15` |

## Identities and formulas

* Aggregate amount identities are
  `aggregate:pnl:month:<metric>:2026-11:actual_vs_budget:<actual|comparison|variance|variance_pct>`.
* Margin identities are
  `aggregate:margin:month:<kind>:2026-11:actual_vs_budget:<actual|comparison|difference>`.
* Leaf identities are `pnl:leaf:<account>:2026-11` for the absolute variance,
  `:actual` and `:pct` for the other roles.
* Contribution identities are
  `contribution:2026-11:contribution:operating_result:<account>:impact`.
* Decomposition identities are
  `decomposition:<account>:2026-11:<rate|volume|unexplained>`.
* Window identities are `aggregate:pnl:<ytd|qtd>:cogs:<token>:actual_vs_budget:<role>`.
* Relative variance is `(actual − budget) / abs(budget)`, computed at 28
  significant digits. A zero budget has no percentage and is never zero.
* A revenue contribution adds its variance; a cost contribution subtracts it.
* Rate effect is `(actual rate − budget rate) × actual quantity`; volume effect
  is `(actual quantity − budget quantity) × budget rate`. The two reconcile
  exactly to the subscription variance, so the unexplained residual is zero.
* YTD is eleven complete months; QTD is October plus November. Revenue windows
  are deliberately unavailable because partner revenue exists only in
  November; cost windows are complete.
