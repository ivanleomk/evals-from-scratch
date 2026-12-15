from importlib import import_module
from pathlib import Path
import sys

import pytest

import config

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "steps"))


def test_mask_api_key() -> None:
    assert config.mask_api_key("short") == "****"
    assert config.mask_api_key("AQ.1234567890XYZ") == "AQ.1...0XYZ"


def test_get_gemini_api_key_rejects_missing_and_placeholder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setattr(config, "load_dotenv", lambda *args, **kwargs: False)

    with pytest.raises(RuntimeError, match="GEMINI_API_KEY is not set"):
        config.get_gemini_api_key()

    monkeypatch.setenv("GEMINI_API_KEY", "your-gemini-api-key")
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY is not set"):
        config.get_gemini_api_key()

    monkeypatch.setenv("GEMINI_API_KEY", "AQ.valid_test_key_12345")
    assert config.get_gemini_api_key() == "AQ.valid_test_key_12345"


def test_load_system_prompt_by_name_and_path() -> None:
    name, text = config.load_system_prompt("v0_baseline")
    assert name == "v0_baseline"
    assert "index.html" in text

    craft_name, craft_text = config.load_system_prompt("v2_craft")
    assert craft_name == "v2_craft"
    assert "Visual Craft Principles" in craft_text

    with pytest.raises(FileNotFoundError, match="Available prompts"):
        config.load_system_prompt("does_not_exist")


def test_single_shot_prompt_builder() -> None:
    step01 = import_module("01_single_shot")
    built = step01.build_user_prompt("Build a timer.")
    assert "Build a timer." in built
    assert "```html" in built
