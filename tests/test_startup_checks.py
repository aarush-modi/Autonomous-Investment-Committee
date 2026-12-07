"""First-run checks: missing or placeholder API keys fail fast with a clear message."""
import importlib.util
from pathlib import Path

import httpx
import pytest
from anthropic import AuthenticationError

from config.settings import Settings, is_unset_key


@pytest.mark.parametrize("value", [None, "", "   ", "your-anthropic-api-key", " your-fred-api-key\n"])
def test_unset_keys_are_detected(value):
    assert is_unset_key(value)


def test_real_looking_key_is_accepted():
    assert not is_unset_key("sk-ant-abc123")


def _settings(anthropic_key, fred_key):
    s = Settings()
    s.ANTHROPIC_API_KEY = anthropic_key
    s.FRED_API_KEY = fred_key
    return s


def test_missing_anthropic_key_is_an_error():
    errors, warnings = _settings("your-anthropic-api-key", "fred-key").check_keys()
    assert len(errors) == 1 and "ANTHROPIC_API_KEY" in errors[0]
    assert warnings == []


def test_missing_fred_key_is_only_a_warning():
    errors, warnings = _settings("sk-ant-abc123", "").check_keys()
    assert errors == []
    assert len(warnings) == 1 and "FRED_API_KEY" in warnings[0]


def test_fred_tool_degrades_without_key(monkeypatch):
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    from src.tools.market import fred
    monkeypatch.setattr(fred, "provider", fred.FredProvider())
    result = fred.get_economic_indicators("inflation")
    assert "FRED_API_KEY is not set" in result


def _load_cli(monkeypatch, anthropic_key):
    path = Path(__file__).resolve().parents[1] / "scripts" / "run_committee.py"
    spec = importlib.util.spec_from_file_location("run_committee_cli", path)
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    monkeypatch.setattr(cli, "settings", _settings(anthropic_key, "fred-key"))
    return cli


ARGS = ["--ticker", "NVDA", "--hypothesis", "test"]


def test_cli_exits_before_running_when_key_missing(monkeypatch, capsys):
    cli = _load_cli(monkeypatch, "")

    async def should_not_run(*args):
        raise AssertionError("committee ran without an API key")

    monkeypatch.setattr(cli, "run_committee", should_not_run)
    assert cli.main(ARGS) == 1
    assert "ANTHROPIC_API_KEY is not set" in capsys.readouterr().err


def test_cli_reports_rejected_key(monkeypatch, capsys):
    cli = _load_cli(monkeypatch, "sk-ant-wrong")

    async def reject(*args):
        request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
        response = httpx.Response(401, request=request)
        raise AuthenticationError("invalid x-api-key", response=response, body=None)

    monkeypatch.setattr(cli, "run_committee", reject)
    assert cli.main(ARGS) == 1
    assert "Anthropic rejected ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_cli_exits_nonzero_when_chair_fails(monkeypatch):
    cli = _load_cli(monkeypatch, "sk-ant-abc123")

    async def chair_failed(*args):
        return False

    monkeypatch.setattr(cli, "run_committee", chair_failed)
    assert cli.main(ARGS) == 1


async def test_no_report_written_when_chair_fails(monkeypatch, tmp_path, capsys):
    from src.pipeline import runner

    class FailedOrchestrator:
        async def run_with_chair(self, thesis):
            return {"recommendation": "[Committee Chair could not complete]", "agent_outputs": {}, "success": False}

    monkeypatch.setattr(runner, "CommitteeOrchestrator", FailedOrchestrator)
    output = tmp_path / "nvda.md"

    assert await runner.run_committee("NVDA", "test thesis", str(output)) is False
    assert not (tmp_path / "nvda.html").exists()
    assert "No report was written" in capsys.readouterr().out
