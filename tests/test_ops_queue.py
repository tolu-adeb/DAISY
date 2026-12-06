"""The live site reads the test site's runner and ops files through the research/books symlink."""

def test_live_reads_the_test_sites_runner_through_the_books_symlink(tmp_path):
    from abg.research_bot import ops as O
    test_data, live_data = tmp_path / "test", tmp_path / "live"
    (test_data / "research" / "books").mkdir(parents=True)
    (test_data / "research" / "runner").mkdir()
    (test_data / "research" / "runner" / "batch30.json").write_text('{"status": "done"}')
    (live_data / "research").mkdir(parents=True)
    (live_data / "research" / "books").symlink_to(test_data / "research" / "books")
    assert O.research_home(live_data) == (test_data / "research").resolve()
    assert O.research_home(test_data) == test_data / "research"
