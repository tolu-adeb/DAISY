def test_selftest():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import live_entry_report as L
    L.selftest()
    assert L.registered() == L.fingerprint()
