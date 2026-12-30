import pathlib

from amr_diagnostics.research_logger import log_root


def test_empty_log_dir_means_home_not_current_directory(tmp_path):
    assert log_root("") == pathlib.Path.home() / "amr_logs"      # what greenhouse_amr.launch.py passes by default
    assert log_root("~/x") == pathlib.Path.home() / "x"
    assert log_root(str(tmp_path)) == tmp_path
