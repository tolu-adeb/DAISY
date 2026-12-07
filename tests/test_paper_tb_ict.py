"""paper_tb_ict.minute_days keeps QQQ's regular session only, per NY day, across pages. Made-up bars."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import paper_tb_ict as P  # noqa: E402


class _R:
    def __init__(self, j): self.j = j
    def raise_for_status(self): pass
    def json(self): return self.j


class _Cl:
    def __init__(self, pages): self.pages = pages
    def get(self, url, params, headers): return _R(self.pages.pop(0))


def test_minute_days_regular_session_and_paging():
    b = lambda t, c: {"t": t, "o": c, "h": c + 1, "l": c - 1, "c": c}  # noqa: E731
    pages = [{"bars": {"QQQ": [b("2026-12-07T14:29:00Z", 1), b("2026-12-07T14:30:00Z", 2)]}, "next_page_token": "x"},
             {"bars": {"QQQ": [b("2026-12-07T20:59:00Z", 3), b("2026-12-07T21:00:00Z", 4)]}}]
    d = P.minute_days(_Cl(pages), {}, "s", "e")
    (day, (m, o, h, l, c)), = d.items()
    assert str(day.date()) == "2026-12-07" and list(m) == [570, 959] and list(c) == [2, 3]
