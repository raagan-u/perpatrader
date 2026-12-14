import pytest
from pydantic import ValidationError

from perpatrader.config import Settings

MAINNET_ADDRESS = "0x3333333333333333333333333333333333333333"


def test_mainnet_is_read_only_and_needs_only_a_public_address() -> None:
    with pytest.raises(ValidationError, match="requires HYPERLIQUID_MAINNET_ACCOUNT_ADDRESS"):
        Settings(execution_network="mainnet")
    settings = Settings(
        execution_network="mainnet", hyperliquid_mainnet_account_address=MAINNET_ADDRESS
    )
    assert settings.execution_network == "MAINNET"


def test_testnet_and_mainnet_credentials_are_never_loaded_together() -> None:
    with pytest.raises(ValidationError, match="never loaded together"):
        Settings(
            execution_network="mainnet",
            hyperliquid_mainnet_account_address=MAINNET_ADDRESS,
            hyperliquid_testnet_private_key="0x" + "11" * 32,
        )


def test_testnet_requires_environment_secrets() -> None:
    with pytest.raises(ValidationError, match="TESTNET execution requires"):
        Settings(execution_network="testnet")


def test_testnet_configuration_is_explicitly_labelled() -> None:
    settings = Settings(
        execution_network="testnet",
        hyperliquid_testnet_private_key="0x" + "11" * 32,
        hyperliquid_testnet_account_address="0x2222222222222222222222222222222222222222",
    )
    assert settings.execution_network == "TESTNET"
    assert "1111111111111111" not in repr(settings)


def test_blank_compose_testnet_values_do_not_break_paper() -> None:
    settings = Settings(
        execution_network="paper",
        hyperliquid_testnet_private_key="",
        hyperliquid_testnet_account_address="",
    )
    assert settings.execution_network == "PAPER"


def test_model_generation_limits_are_bounded_and_reasoning_is_configurable() -> None:
    assert Settings.model_fields["openrouter_reasoning_effort"].default is None
    settings = Settings(
        model_maximum_output_tokens=1_500,
        openrouter_reasoning_effort="",
    )

    assert settings.model_maximum_output_tokens == 1_500
    assert settings.openrouter_reasoning_effort is None

    with pytest.raises(ValidationError):
        Settings(model_maximum_output_tokens=100)


def test_active_model_profile_reports_the_real_provider_model() -> None:
    assert Settings(openrouter_api_key=None, model_profile="demo").active_model_profile == "demo"
    assert (
        Settings(
            openrouter_api_key="test-key",
            openrouter_model="meta/muse-ember-1.1:free",
        ).active_model_profile
        == "openrouter:meta/muse-ember-1.1:free"
    )


def test_approval_is_the_default_and_mainnet_can_never_be_automatic() -> None:
    assert Settings().approval_mode == "approval"
    assert Settings(approval_mode="auto").approval_mode == "auto"
    with pytest.raises(ValidationError, match="MAINNET always requires per-order approval"):
        Settings(
            execution_network="mainnet",
            hyperliquid_mainnet_account_address="0x3333333333333333333333333333333333333333",
            approval_mode="auto",
        )
    with pytest.raises(ValidationError):
        Settings(approval_mode="yolo")
