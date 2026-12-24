from unittest import mock

from django.db import OperationalError, connection
from django.test import TestCase
from django.urls import reverse

from core import db_wake


class HealthTest(TestCase):
    def test_health_without_session(self):
        response = self.client.get("/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"ok")


class DatabaseWakeTest(TestCase):
    def setUp(self):
        sleep = mock.patch.object(db_wake.time, "sleep")
        self.sleep = sleep.start()
        self.addCleanup(sleep.stop)

    def test_retries_until_database_answers(self):
        real = connection.ensure_connection
        calls = {"n": 0}

        def flaky():
            calls["n"] += 1
            if calls["n"] < 3:
                raise OperationalError("database is starting up")
            return real()

        with mock.patch.object(connection, "ensure_connection", side_effect=flaky), \
                mock.patch.object(connection, "close"):
            response = self.client.get(reverse("login"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.sleep.call_count, 2)

    def test_gives_up_with_503_instead_of_500(self):
        with mock.patch.object(connection, "ensure_connection", side_effect=OperationalError("down")), \
                mock.patch.object(connection, "close"):
            response = self.client.get(reverse("login"))

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response["Retry-After"], "5")
