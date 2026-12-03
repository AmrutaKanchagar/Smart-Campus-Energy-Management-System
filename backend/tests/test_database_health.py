import unittest
from unittest.mock import patch

from sqlalchemy.exc import OperationalError

from app import create_app
from app.database.connection import (
    DatabaseConfigurationError,
    check_database_connection,
    db,
)


class DatabaseConnectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app(
            {
                "TESTING": True,
                "MYSQL_USER": "test_user",
                "MYSQL_PASSWORD": "test_password",
                "SQLALCHEMY_DATABASE_URI": (
                    "mysql+mysqlconnector://test_user:test_password"
                    "@127.0.0.1:3306/test_database"
                ),
            }
        )

    def test_connection_check_executes_select_one(self) -> None:
        with self.app.app_context():
            engine = db.engine
            with patch.object(engine, "connect") as connect:
                check_database_connection()

        connect.assert_called_once_with()
        connect.return_value.__enter__.return_value.execute.assert_called_once()

    def test_connection_check_propagates_database_failure(self) -> None:
        failure = OperationalError(
            "SELECT 1", {}, Exception("private connection detail")
        )
        with self.app.app_context():
            engine = db.engine
            with patch.object(engine, "connect", side_effect=failure):
                with self.assertRaises(OperationalError):
                    check_database_connection()

    def test_health_endpoint_reports_connected(self) -> None:
        with patch("app.routes.health.check_database_connection"):
            response = self.app.test_client().get("/api/health/database")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json(),
            {"status": "ok", "database": "connected"},
        )

    def test_health_endpoint_hides_connection_error_details(self) -> None:
        failure = OperationalError(
            "SELECT 1", {}, Exception("private connection detail")
        )
        with patch(
            "app.routes.health.check_database_connection",
            side_effect=failure,
        ):
            response = self.app.test_client().get("/api/health/database")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.get_json(),
            {"status": "error", "database": "unavailable"},
        )
        self.assertNotIn(b"private connection detail", response.data)
        self.assertNotIn(b"test_password", response.data)

    def test_health_endpoint_remains_available(self) -> None:
        response = self.app.test_client().get("/api/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "ok"})

    def test_connection_check_rejects_missing_username(self) -> None:
        app = create_app(
            {
                "TESTING": True,
                "MYSQL_USER": None,
                "MYSQL_PASSWORD": "test_password",
                "SQLALCHEMY_DATABASE_URI": (
                    "mysql+mysqlconnector://test_user:test_password"
                    "@127.0.0.1:3306/test_database"
                ),
            }
        )
        with app.app_context():
            with self.assertRaises(DatabaseConfigurationError):
                check_database_connection()


if __name__ == "__main__":
    unittest.main()
