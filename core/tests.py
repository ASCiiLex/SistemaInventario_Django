from unittest import mock

from django.db import OperationalError, connection
from django.test import TestCase, override_settings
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

    def test_dead_persistent_connection_is_replaced_inside_the_retries(self):
        # Una conexión reutilizada que PostgreSQL ya cerró se detecta aquí y no en la vista, con un 500
        calls = []
        with mock.patch.object(connection, "close_if_health_check_failed", side_effect=lambda: calls.append("check")), \
                mock.patch.object(connection, "ensure_connection", side_effect=lambda: calls.append("connect")):
            self.assertTrue(db_wake.DatabaseWakeMiddleware(lambda request: None)._connect())

        self.assertEqual(calls, ["check", "connect"])

    def request_with_database_down(self, method="get", **headers):
        with mock.patch.object(connection, "ensure_connection", side_effect=OperationalError("down")), \
                mock.patch.object(connection, "close"):
            return getattr(self.client, method)(reverse("login"), **headers)

    def test_full_page_get_gets_html_that_reloads_itself(self):
        response = self.request_with_database_down()

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response["Retry-After"], "5")
        self.assertTrue(response["Content-Type"].startswith("text/html"))
        self.assertContains(response, '<meta http-equiv="refresh" content="5">', status_code=503)
        self.assertContains(response, "La base de datos se está despertando", status_code=503)

    def test_htmx_and_post_keep_plain_text(self):
        for response in (
            self.request_with_database_down(headers={"HX-Request": "true"}),
            self.request_with_database_down(method="post"),
        ):
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response["Retry-After"], "5")
            self.assertTrue(response["Content-Type"].startswith("text/plain"))
            self.assertNotContains(response, "<html", status_code=503)


# Los ajustes de seguridad de settings.prod, sin cargar el resto de producción
PROD_SECURITY = dict(SECURE_HSTS_SECONDS=2592000, SECURE_SSL_REDIRECT=False,
                     SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"))


@override_settings(**PROD_SECURITY)
class HttpsTest(TestCase):
    def test_hsts_only_over_https(self):
        https = self.client.get(reverse("login"), headers={"X-Forwarded-Proto": "https"})
        self.assertEqual(https["Strict-Transport-Security"], "max-age=2592000")

        http = self.client.get(reverse("login"))
        self.assertNotIn("Strict-Transport-Security", http)

    def test_health_answers_over_plain_http(self):
        response = self.client.get("/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"ok")
