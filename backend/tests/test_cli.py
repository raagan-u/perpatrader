import pytest

from perpatrader import cli


def test_flatten_is_rejected_outside_kill(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["perpatrader.cli", "rearm", "--flatten"])
    with pytest.raises(SystemExit) as exit_info:
        cli.main()
    assert exit_info.value.code == 2
