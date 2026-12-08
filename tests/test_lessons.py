from abg.research_bot import lessons as L

MD = """# Title
Intro line.

## What works (clean)
- **Supply gets sold.** Form D is the core edge (formd20_short 1.51,
  holdout 1.53).
1. The morning move carries on (best at 10:30, Sharpe 0.89). It holds out of sample.

## What doesn't
- Stacking filters (strong days) made it worse every time (batches 85, 87).

## Ingredients for mixes
Kept so mixes can use them.

| book | Sharpe 2020-on | note |
|---|---|---|
| a | 0.92 | best |
| b | not in data | - |

## Latest
- b98: a mix adds return, not Sharpe -> mixes stay
  hindsight.
"""


def test_lessons_split_into_plain_headlines_steps_and_bars():
    v = L.parse(MD)
    works, closed, ing, log = v["sections"]
    assert [s["kind"] for s in v["sections"]] == ["works", "closed", "ingredients", "log"]
    assert works["items"][0] == {"head": "Supply gets sold.", "more": "Form D is the core edge (formd20_short 1.51, holdout 1.53)."}
    assert works["items"][1]["head"] == "The morning move carries on."
    assert closed["items"][0]["head"] == "Stacking filters made it worse every time."
    assert ing["table"]["sharpe"] == [0.92, None] and ing["note"] == "Kept so mixes can use them."
    assert log["items"][0] == {"tag": "Batch 98", "learned": "a mix adds return, not Sharpe", "next": "mixes stay hindsight."}
    assert {"Sharpe", "Form D", "Mix", "Hindsight"} <= {w["term"] for w in v["words"]}


def test_both_real_files_read_and_unknown_kind_is_not_in_data():
    for k in ("stocks", "futures"):
        assert L.view(k)["sections"]
    assert L.view("nope")["note"] == "not in data"


def test_paper_section_is_its_own_kind_and_missing_reads_not_in_data(tmp_path, monkeypatch):
    md = "# L\n\n## What works\n- **A** b.\n\n## What paper taught us\n- **Costs were higher than tested.** detail.\n"
    o = L.parse(md)
    assert [s["kind"] for s in o["sections"]] == ["works", "paper"]
    (tmp_path / "lessons-stocks.md").write_text("# L\n\n## What works\n- **A** b.\n")
    monkeypatch.setattr(L, "DOCS", tmp_path)
    v = L.view("stocks")
    assert v["paper"]["missing"] and v["paper"]["note"].startswith("not in data")
