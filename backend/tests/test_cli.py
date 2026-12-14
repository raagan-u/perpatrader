import pytest

from perpatrader import cli


def test_flatten_is_rejected_outside_kill(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["perpatrader.cli", "rearm", "--flatten"])
    with pytest.raises(SystemExit) as exit_info:
        cli.main()
    assert exit_info.value.code == 2


def test_cli_acts_as_the_ui_principal_so_the_kill_switch_is_one_switch() -> None:
    from perpatrader.api.auth import DESK_ACTOR_ID

    assert cli.CLI_ACTOR == DESK_ACTOR_ID == "default-trader"
