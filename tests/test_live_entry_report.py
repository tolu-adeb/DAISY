def test_selftest():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import live_entry_report as L
    L.selftest()
    assert L.registered() == L.fingerprint()


def test_follow_ups_selftest():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import replay_check
    import reversal_batch210 as B210
    replay_check.selftest()
    B210.selftest()
    assert B210.registered() == B210.fingerprint()
