import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.businesses.models import BusinessMembership, Role
from apps.businesses.services import create_business
from apps.onboarding.models import GuideProgress

pytestmark = pytest.mark.django_db
URL = "/api/v1/auth/onboarding/"


def payload(status, step, business_id=None):
    return {"status": status, "step": step, "business_id": str(business_id) if business_id else None}


def save(client, data, version, expected=200):
    response = client.put(URL, data, format="json", HTTP_IF_MATCH=f'"{version}"')
    assert response.status_code == expected, response.content
    return response.json()


def test_first_login_progress_resume_finish_and_replay():
    user = get_user_model().objects.create_user(username="new-tour", password="tour-test-password")
    business = create_business(actor=user, name="Guía de prueba")
    client = APIClient()
    assert client.get(URL).status_code == 403
    client.force_login(user)
    first = client.get(URL)
    assert first.json() == {"guide_version": 1, "status": "pending", "step": "welcome",
                            "business_id": None, "version": 1}
    assert first["ETag"] == '"1"'
    assert not GuideProgress.objects.filter(user=user).exists()
    assert client.put(URL, payload("in_progress", "workspace", business.pk), format="json").status_code == 428
    progress = save(client, payload("in_progress", "workspace", business.pk), 1)
    assert progress["version"] == 2
    paused = save(client, payload("paused", "search", business.pk), 2)
    assert paused["status"] == "paused" and paused["version"] == 3
    save(client, payload("completed", "finish", business.pk), 2, 412)
    client.logout()
    other_session = APIClient()
    other_session.force_login(user)
    assert other_session.get(URL).json() == paused
    progress = save(other_session, payload("in_progress", "search", business.pk), 3)
    completed = save(other_session, payload("completed", "finish", business.pk), progress["version"])
    assert completed["status"] == "completed"
    assert other_session.get(URL).json() == completed
    replay = save(other_session, payload("in_progress", "workspace", business.pk), completed["version"])
    assert replay["status"] == "in_progress"
    assert GuideProgress.objects.filter(user=user).count() == 1


def test_personal_state_strict_contract_and_business_isolation():
    users = get_user_model()
    owner = users.objects.create_user(username="guide-owner")
    viewer = users.objects.create_user(username="guide-viewer")
    own = create_business(actor=owner, name="Empresa del guía")
    inaccessible = create_business(actor=users.objects.create_user(username="unrelated"), name="Ajena")
    BusinessMembership.objects.create(business=own, user=viewer, role=Role.VIEWER)
    client = APIClient()
    client.force_login(viewer)
    save(client, payload("in_progress", "workspace", inaccessible.pk), 1, 400)
    save(client, {"Status": "in_progress", "step": "welcome", "business_id": None}, 1, 400)
    save(client, payload("completed", "search", own.pk), 1, 400)
    save(client, payload("in_progress", "invented", own.pk), 1, 400)
    progress = save(client, payload("in_progress", "search", own.pk), 1)
    assert progress["business_id"] == str(own.pk)
    client.force_login(owner)
    assert client.get(URL).json()["status"] == "pending"
    client.force_login(viewer)
    BusinessMembership.objects.filter(business=own, user=viewer).delete()
    assert client.get(URL).json()["business_id"] is None
    assert GuideProgress.objects.get(user=viewer).step == "search"


def test_skip_is_persistent_even_without_a_business():
    user = get_user_model().objects.create_user(username="no-company")
    client = APIClient()
    client.force_login(user)
    done = save(client, payload("skipped", "welcome"), 1)
    assert done["status"] == "skipped"
    assert client.get(URL).json() == done
    assert save(client, payload("skipped", "welcome"), done["version"]) == done
