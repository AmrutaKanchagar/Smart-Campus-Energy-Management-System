from flask import Flask

from app.config import Config
from app.database.connection import db
from app.routes.health import health_bp
from app.routes.dashboard import dashboard_bp
from app.routes.forecast import forecast_bp


def create_app(config_overrides: dict[str, object] | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)
    if config_overrides:
        app.config.update(config_overrides)
    db.init_app(app)
    app.register_blueprint(health_bp, url_prefix="/api")
    app.register_blueprint(dashboard_bp, url_prefix="/api/dashboard")
    app.register_blueprint(forecast_bp, url_prefix="/api/forecast")
    return app
