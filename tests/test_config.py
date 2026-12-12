import pytest

from bot.config import ConfigError, load_config


def test_loads_token_and_guild():
    config = load_config({"DISCORD_TOKEN": " abc ", "DEV_GUILD_ID": "123"})
    assert (config.token, config.dev_guild_id) == ("abc", 123)


def test_guild_is_optional():
    assert load_config({"DISCORD_TOKEN": "abc", "DEV_GUILD_ID": ""}).dev_guild_id is None


@pytest.mark.parametrize("env", [{}, {"DISCORD_TOKEN": "   "}])
def test_missing_token(env):
    with pytest.raises(ConfigError, match="DISCORD_TOKEN"):
        load_config(env)


@pytest.mark.parametrize("value", ["abc", "-1", "²"])
def test_bad_guild_id(value):
    with pytest.raises(ConfigError, match="DEV_GUILD_ID"):
        load_config({"DISCORD_TOKEN": "abc", "DEV_GUILD_ID": value})


def test_token_not_in_repr():
    assert "secret" not in repr(load_config({"DISCORD_TOKEN": "secret"}))
