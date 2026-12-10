from backend.core.config import Settings
from backend.workers.celery_app import create_celery_app


def test_diagnostic_task_runs_without_infrastructure():
    settings = Settings(
        _env_file=None,
        postgres_password="test",
        redis_host="127.0.0.1",
        redis_port=6380,
        redis_db=0,
    )
    with create_celery_app(settings) as app:
        assert app.conf.broker_url == "redis://127.0.0.1:6380/0"
        assert app.conf.result_backend == app.conf.broker_url
        assert app.tasks["flowpilot.diagnostic"].apply(throw=True).get() == "ok"
