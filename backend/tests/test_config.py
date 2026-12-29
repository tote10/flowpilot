from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from sqlalchemy import make_url

from backend.core.config import ROOT_ENV_FILE, Settings
from backend.db.session import create_database_engine


def test_root_env_and_environment_override(tmp_path, monkeypatch):
    assert ROOT_ENV_FILE == Path(__file__).resolve().parents[2] / ".env"
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "POSTGRES_PASSWORD='unit@password#test'\nPOSTGRES_PORT=6432\n"
        'CORS_ORIGINS=["https://flowpilot.example"]\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(
        Settings, "model_config", {**Settings.model_config, "env_file": dotenv}
    )
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    monkeypatch.setenv("POSTGRES_PORT", "7432")
    monkeypatch.chdir(tmp_path.parent)

    settings = Settings()

    assert settings.postgres_port == 7432
    assert settings.cors_origins == ["https://flowpilot.example"]
    assert settings.database_url.password == "unit@password#test"
    assert "unit@password#test" not in repr(settings)


def test_password_survives_url_and_reaches_psycopg(monkeypatch):
    password = "unit@password#test%"
    settings = Settings(_env_file=None, postgres_password=password)
    assert (
        make_url(settings.database_url.render_as_string(hide_password=False)).password
        == password
    )
    assert password not in str(settings.database_url)

    engine = create_database_engine(settings)
    captured = SimpleNamespace()

    def capture(**kwargs):
        captured.kwargs = kwargs
        raise StopIteration

    monkeypatch.setattr(engine.dialect, "connect", capture)
    try:
        with pytest.raises(StopIteration):
            engine.connect()
        assert captured.kwargs["password"] == password
        assert captured.kwargs["connect_timeout"] == settings.dependency_timeout_seconds
    finally:
        engine.dispose()


def test_studio_resource_limits_have_configurable_safe_defaults():
    settings = Settings(_env_file=None, postgres_password="test")
    assert settings.studio_max_columns == 256
    assert settings.studio_scratch_bytes == 256 * 1024**2
    assert settings.studio_export_bytes == 64 * 1024**2
    assert settings.studio_record_bytes == 1024**2
    with pytest.raises(ValidationError):
        Settings(_env_file=None, postgres_password="test", studio_max_columns=50)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, postgres_password="test", studio_export_bytes=0)


@pytest.mark.parametrize(
    "origin", ["*", "https://example.com/", "https://user@example.com"]
)
def test_cors_requires_explicit_origins(origin):
    with pytest.raises(ValidationError, match="explicit HTTP"):
        Settings(_env_file=None, postgres_password="test", cors_origins=[origin])
