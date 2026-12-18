from backend.app.settings import Settings


def test_defaults_run_offline() -> None:
    settings = Settings(_env_file=None)
    assert settings.llm_provider == "fake"
    assert not settings.langfuse_enabled


def test_comma_separated_lists_are_split() -> None:
    settings = Settings(_env_file=None, allowed_origins="http://a, http://b", gemini_model="m1, m2")
    assert settings.cors_origins == ["http://a", "http://b"]
    assert settings.gemini_models == ["m1", "m2"]
