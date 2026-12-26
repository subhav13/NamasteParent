"""The family's own calls: one a day at most, only their own, and never the companion's."""

from datetime import datetime, timedelta

import pytest
from conftest import OTHER_USER_ID

from app.utils.scheduling import to_local, utc_now

TODAY = to_local(utc_now(), "Asia/Kolkata").date()


def day(ago: int = 0) -> str:
    return (TODAY - timedelta(days=ago)).isoformat()


@pytest.fixture
def parent(add_parent):
    return add_parent()


def days(response) -> list[str]:
    return [talk["day"] for talk in response.json()["days"]]


def url(parent, when: str = "") -> str:
    return f"/api/parents/{parent['id']}/family-calls{when and '/' + when}"


def test_saying_it_twice_counts_once(client, parent):
    for _ in range(3):
        saved = client.put(url(parent, day()))
        assert (saved.json()["goal"], days(saved)) == (3, [day()])
    assert days(client.put(url(parent, day(2)))) == [day(2), day()]
    assert days(client.get(url(parent))) == [day(2), day()]


def test_saying_it_again_moves_the_moment_on(client, parent, db):
    """A talk after a later check-in must be able to say so."""
    db.add("family_calls", {"parent_id": parent["id"], "day": day(), "created_at": "2020-01-01T00:00:00Z"})
    [talk] = client.put(url(parent, day())).json()["days"]
    assert talk["day"] == day()
    assert datetime.fromisoformat(talk["created_at"]) > utc_now() - timedelta(minutes=1)
    assert len(db.rows("family_calls")) == 1


def test_a_day_can_be_taken_back(client, parent):
    client.put(url(parent, day()))
    assert days(client.delete(url(parent, day()))) == []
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
    add_log(
        parent,
        status="completed",
        created_at="2027-01-04T05:00:00+00:00",  # 10:30 on the parent's clock
        extracted_data={"medicine_answers": [answer, answer | {"dose": "dinner"}]},
    )
    [log] = client.get(f"/api/parents/{parent['id']}/logs").json()
    # A call saved without days is given them when read: dinner had not come by half past ten.
    assert log["medicine_answers"] == [
        answer | {"day": "2027-01-04"},
        answer | {"dose": "dinner", "day": "2027-01-03"},
    ]


def test_the_api_sends_the_grades_a_note_was_given(client, parent, add_log):
    add_log(parent, status="completed", extracted_data={"mood_score": 2, "sleep_score": 0})
    [log] = client.get(f"/api/parents/{parent['id']}/logs").json()
    assert (log["mood_score"], log["sleep_score"]) == (2, 0)
