"""Route-level authorization over HTTP against real Postgres.

Only get_current_user is faked (act_as); verify_ownership_or_admin, get_current_admin_user
and get_accessible_photo run for real. Firebase, S3 and Gemini are never reached:
every denied request stops before any external call.
"""

import pytest

from db_models import DiaryEntryModel, PhotoModel, UserModel

# User B acting on user A's resources.
CROSS_USER_CASES = [
    ("GET", "/users/user-a", None, 403),
    ("PUT", "/users/user-a", {"displayName": "hacked"}, 403),
    ("DELETE", "/users/user-a", None, 403),
    ("GET", "/users/user-a/entries", None, 403),
    ("GET", "/users/user-a/entries/count", None, 403),
    ("GET", "/users/user-a/entries/entry-a", None, 403),
    ("PUT", "/users/user-a/entries/entry-a", {"content": "hacked"}, 403),
    ("DELETE", "/users/user-a/entries/entry-a", None, 403),
    ("DELETE", "/users/user-a/entries/", None, 403),
    ("GET", "/screenshots/user/user-a", None, 403),
    ("GET", "/screenshots/photo-a", None, 403),
    # These routes look up the photo by (photoId, current user), so another user's photo is "not found".
    ("DELETE", "/screenshots/photo-a", None, 404),
    ("POST", "/screenshots/photo-a/generate", None, 404),
    # Jobs are looked up by id; other users' jobs are reported as "not found".
    ("GET", "/screenshots/jobs/job-a", None, 404),
]

ADMIN_ONLY_PATHS = ["/users/", "/admin/users", "/admin/screenshots", "/admin/entries"]


@pytest.mark.parametrize("method,path,body,expected", CROSS_USER_CASES)
async def test_user_cannot_touch_another_users_data(client, act_as, seed, db_session, method, path, body, expected):
    act_as("b")

    response = await client.request(method, path, json=body)

    assert response.status_code == expected
    # A's data is untouched.
    db_session.expunge_all()
    assert (await db_session.get(UserModel, seed["a"])).display_name == "A"
    assert await db_session.get(PhotoModel, seed["photo"]) is not None
    assert (await db_session.get(DiaryEntryModel, seed["entry"])).content == "A's diary"


@pytest.mark.parametrize("path", ADMIN_ONLY_PATHS)
async def test_admin_only_routes_reject_regular_users(client, act_as, seed, path):
    act_as("a")

    response = await client.get(path)

    assert response.status_code == 403


@pytest.mark.parametrize("actor", ["a", "admin"])
async def test_owner_and_admin_can_read_generation_job(client, act_as, seed, actor):
    act_as(actor)

    response = await client.get(f"/screenshots/jobs/{seed['job']}")

    assert response.status_code == 200
    assert response.json() == {"jobId": seed["job"], "status": "pending", "entry": None}


@pytest.mark.parametrize("actor", ["a", "admin"])
async def test_owner_and_admin_can_list_entries(client, act_as, seed, actor):
    act_as(actor)

    response = await client.get("/users/user-a/entries")

    assert response.status_code == 200
    assert [e["entryId"] for e in response.json()] == [seed["entry"]]


async def test_owner_gets_404_for_missing_entry(client, act_as, seed):
    act_as("a")

    response = await client.get("/users/user-a/entries/does-not-exist")

    assert response.status_code == 404


async def test_owner_edit_switches_entry_to_manual_mode(client, act_as, seed):
    act_as("a")

    response = await client.put(f"/users/user-a/entries/{seed['entry']}", json={"content": "Edited by me"})

    assert response.status_code == 200
    body = response.json()
    assert body["content"] == "Edited by me"
    assert body["mode"] == "manual"
    assert body["editedAt"] is not None
