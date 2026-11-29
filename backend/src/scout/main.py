"""Production entrypoint: ``uvicorn scout.main:app``."""

from scout.app import create_app
from scout.config import Settings
from scout.jobs import ArqJobQueue
from scout.wiring import build_dependencies

settings = Settings()
app = create_app(settings, build_dependencies(settings, ArqJobQueue(settings.redis_url)))
