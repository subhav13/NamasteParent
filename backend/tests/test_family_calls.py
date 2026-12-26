"""The family's own calls: one a day at most, only their own, and never the companion's."""

from datetime import timedelta

import pytest
from conftest import OTHER_USER_ID

from app.utils.scheduling import to_local, utc_now

TODAY = to_local(utc_now(), "Asia/Kolkata").date()


def day(ago: int = 0) -> str:
    return (TODAY - timedelta(days=ago)).isoformat()


@pytest.fixture
def parent(add_parent):
    return add_parent()


def url(parent, when: str = "") -> str:
    return f"/api/parents/{parent['id']}/family-calls{when and '/' + when}"


def test_saying_it_twice_counts_once(client, parent):
    for _ in range(3):
        assert client.put(url(parent, day())).json() == {"goal": 3, "days": [day()]}
    assert client.put(url(parent, day(2))).json()["days"] == [day(2), day()]
    assert client.get(url(parent)).json()["days"] == [day(2), day()]


def test_a_day_can_be_taken_back(client, parent):
    client.put(url(parent, day()))
    assert client.delete(url(parent, day())).json()["days"] == []
    assert client.delete(url(parent, day())).status_code == 200  # again changes nothing


def test_the_companions_calls_are_not_the_familys(client, parent, add_log):
    add_log(parent, status="completed", summary="Slept well.")
    assert client.get(url(parent)).json()["days"] == []


@pytest.mark.parametrize("when", [day(-2), day(40), "yesterday", "2027-02-30"])
def test_only_a_real_recent_day_can_be_recorded(client, parent, when):
    assert client.put(url(parent, when)).status_code == 422
    assert client.get(url(parent)).json()["days"] == []


def test_another_familys_calls_cannot_be_read_or_written(client, add_parent, db):
    theirs = add_parent(user_id=OTHER_USER_ID)
    db.add("family_calls", {"parent_id": theirs["id"], "day": day()})
    assert client.get(url(theirs)).status_code == 403
    assert client.put(url(theirs, day(1))).status_code == 403
    assert client.delete(url(theirs, day())).status_code == 403
    assert [row["day"] for row in db.rows("family_calls")] == [day()]
    assert client.get("/api/parents/nobody/family-calls").status_code == 404


def test_a_removed_parent_has_none(client, parent):
    client.put(url(parent, day()))
    assert client.delete(f"/api/parents/{parent['id']}").status_code == 204
    assert client.get(url(parent)).status_code == 404


def test_deleting_the_account_removes_them(client, parent, db):
    client.put(url(parent, day()))
    assert client.delete("/api/user/account").status_code == 204
    assert db.rows("family_calls") == []


def test_signing_in_is_needed(client, parent):
    client.headers.pop("Authorization")
    assert client.get(url(parent)).status_code == 401
    assert client.put(url(parent, day())).status_code == 401


def test_the_goal_is_the_familys_to_change(client, parent):
    saved = client.put(f"/api/parents/{parent['id']}", json={"weekly_call_goal": 5})
    assert saved.json()["weekly_call_goal"] == 5
    assert client.get(url(parent)).json()["goal"] == 5
    assert client.get("/api/parents").json()[0]["weekly_call_goal"] == 5
    for wrong in (0, 8, "often"):
        response = client.put(f"/api/parents/{parent['id']}", json={"weekly_call_goal": wrong})
        assert response.status_code == 422, wrong


def test_the_api_names_which_dose_was_missed(client, parent, add_log):
    answer = {"name": "Amlodipine", "dose": "breakfast", "answer": "forgot it"}
    add_log(parent, status="completed", extracted_data={"medicine_answers": [answer]})
    [log] = client.get(f"/api/parents/{parent['id']}/logs").json()
    assert log["medicine_answers"] == [answer]
