import re

from django.test import Client
from django.urls import reverse

from inventory.tests_suite.base import OrgTestCase
from organizations.middleware import OrganizationMiddleware
from organizations.models import Membership


class SwitchOrganizationTest(OrgTestCase):
    """El cambio de organización solo se hace por POST con CSRF, desde las dos cabeceras."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Membership.objects.create(user=cls.owner, organization=cls.other_org, role=Membership.Roles.STAFF)

    def setUp(self):
        self.login(self.owner)
        self.url = reverse("switch_organization", args=[self.other_org.pk])

    def active_org(self):
        return self.client.session.get(OrganizationMiddleware.SESSION_KEY)

    def test_get_is_rejected_and_keeps_organization(self):
        self.client.get(reverse("dashboard"))
        for headers in ({}, {"HX-Request": "true"}):
            with self.subTest(headers=headers):
                self.assertEqual(self.client.get(self.url, headers=headers).status_code, 405)
                self.assertEqual(self.active_org(), self.org.pk)

    def test_post_switches(self):
        response = self.client.post(self.url)
        self.assertRedirects(response, reverse("dashboard"), fetch_redirect_response=False)
        self.assertEqual(self.active_org(), self.other_org.pk)

    def test_post_with_htmx_switches(self):
        response = self.client.post(self.url, headers={"HX-Request": "true"})
        self.assertEqual(response["HX-Redirect"], reverse("dashboard"))
        self.assertEqual(self.active_org(), self.other_org.pk)

    def test_post_requires_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        self.assertEqual(client.post(self.url).status_code, 403)

    def test_post_to_foreign_organization_is_404(self):
        self.login(self.staff)
        self.assertEqual(self.client.post(self.url).status_code, 404)

    def test_both_headers_post_with_csrf(self):
        html = self.client.get(reverse("dashboard")).content.decode()
        forms = re.findall(rf'<form method="post" action="{re.escape(self.url)}".*?</form>', html, re.S)
        self.assertEqual(len(forms), 2)  # escritorio y móvil
        for form in forms:
            self.assertIn('name="csrfmiddlewaretoken"', form)
        self.assertNotIn(f'href="{self.url}"', html)
