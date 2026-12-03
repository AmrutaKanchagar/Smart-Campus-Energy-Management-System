from flask import current_app
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import text

db = SQLAlchemy()


class DatabaseConfigurationError(RuntimeError):
    """Raised when required database credentials are not configured."""


def check_database_connection() -> None:
    if not current_app.config.get("MYSQL_USER"):
        raise DatabaseConfigurationError("MYSQL_USER is not configured")
    if current_app.config.get("MYSQL_PASSWORD") is None:
        raise DatabaseConfigurationError("MYSQL_PASSWORD is not configured")

    with db.engine.connect() as connection:
        connection.execute(text("SELECT 1"))
