from flask import Blueprint, jsonify
from sqlalchemy.exc import SQLAlchemyError

from app.database.connection import (
    DatabaseConfigurationError,
    check_database_connection,
)

health_bp = Blueprint("health", __name__)


@health_bp.get("/health")
def health_check():
    return jsonify({"status": "ok"})


@health_bp.get("/health/database")
def database_health_check():
    try:
        check_database_connection()
    except (DatabaseConfigurationError, SQLAlchemyError):
        return jsonify({"status": "error", "database": "unavailable"}), 503

    return jsonify({"status": "ok", "database": "connected"})
