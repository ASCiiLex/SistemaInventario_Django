from django.contrib.auth.models import User
from django.test import TestCase, TransactionTestCase

from organizations.models import Membership, Organization


class BaseTestCase(TransactionTestCase):
    """Para tests de concurrencia: cada hilo necesita ver datos ya confirmados."""

    reset_sequences = True

    def setUp(self):
        self.user = User.objects.create_user(
            username="test_user",
            password="test123"
        )

        self.org = Organization.objects.create(
            name="TestOrg",
            owner=self.user
        )


class OrgTestCase(TestCase):
    """Dos organizaciones con un usuario por rol en la primera y un owner en la segunda."""

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("owner", password="x")
        cls.org = Organization.objects.create(name="Org A", slug="org-a", owner=cls.owner)
        Membership.objects.create(user=cls.owner, organization=cls.org, role=Membership.Roles.OWNER)

        cls.admin = cls.make_member(cls.org, "admin", Membership.Roles.ADMIN)
        cls.manager = cls.make_member(cls.org, "manager", Membership.Roles.MANAGER)
        cls.staff = cls.make_member(cls.org, "staff", Membership.Roles.STAFF)

        cls.other_owner = User.objects.create_user("other_owner", password="x")
        cls.other_org = Organization.objects.create(name="Org B", slug="org-b", owner=cls.other_owner)
        Membership.objects.create(
            user=cls.other_owner, organization=cls.other_org, role=Membership.Roles.OWNER
        )

    @staticmethod
    def make_member(org, username, role):
        user = User.objects.create_user(username, password="x")
        Membership.objects.create(user=user, organization=org, role=role)
        return user

    def login(self, user):
        self.client.force_login(user)
