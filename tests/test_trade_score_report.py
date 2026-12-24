def test_selftest():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import trade_score_report as T
    T.selftest()
    assert T.registered() == T.fingerprint()
