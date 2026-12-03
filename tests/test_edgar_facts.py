"""EDGAR annual facts: the first filing of each fiscal year is kept, with the day it reached the SEC."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import edgar_facts as EF  # noqa: E402


def _row(end, val, filed, accn, start=None, form="10-K"):
    r = {"end": end, "val": val, "filed": filed, "accn": accn, "form": form, "fp": "FY"}
    if start:
        r["start"] = start
    return r


def test_first_filed_values_win_and_restatements_never_replace_them():
    cf = {"facts": {"us-gaap": {
        "Assets": {"units": {"USD": [_row("2019-12-31", 900, "2020-02-20", "A1"), _row("2020-12-31", 1000, "2021-02-18", "A2"),
                                     _row("2019-12-31", 905, "2021-02-18", "A2")]}},                  # the comparative, restated
        "StockholdersEquity": {"units": {"USD": [_row("2020-12-31", 400, "2021-02-18", "A2")]}},
        "Revenues": {"units": {"USD": [_row("2020-12-31", 500, "2021-02-18", "A2", start="2020-01-01"),
                                       _row("2020-12-31", 130, "2021-02-18", "A2", start="2020-10-01"),  # a quarter: ignored
                                       _row("2019-12-31", 450, "2020-02-20", "A1", start="2019-01-01")]}},
        "CostOfRevenue": {"units": {"USD": [_row("2020-12-31", 300, "2021-02-18", "A2", start="2020-01-01")]}},
        "NetIncomeLoss": {"units": {"USD": [_row("2020-12-31", 50, "2021-02-18", "A2", start="2020-01-01"),
                                            _row("2020-12-31", 48, "2022-02-17", "A3", start="2020-01-01"),  # restated a year later
                                            _row("2019-12-31", 40, "2020-02-20", "A1", start="2019-01-01"),
                                            _row("2020-09-30", 12, "2020-11-01", "Q3", start="2020-07-01", form="10-Q")]}}},
        "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [_row("2021-02-10", 100, "2021-02-18", "A2")]}},
                "EntityPublicFloat": {"units": {"USD": [_row("2020-06-30", 5000, "2021-02-18", "A2")]}}}}}
    recs = EF.annual_records(cf)
    assert [r["end"] for r in recs] == ["2019-12-31", "2020-12-31"]
    y19, y20 = recs
    assert y19["filed"] == "2020-02-20" and y19["assets"] == 900 and y19["net_income"] == 40      # as first filed
    assert y20["filed"] == "2021-02-18" and y20["net_income"] == 50 and y20["revenue"] == 500 and y20["cost"] == 300
    assert y20["equity"] == 400 and y20["gross_profit"] is None and y19["equity"] is None        # missing stays missing
    assert y20["shares"] == 100 and y20["float"] == 5000 and y20["float_date"] == "2020-06-30"
    assert EF.annual_records({"facts": {}}) == []
