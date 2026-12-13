"""Real-Postgres behavior that mocked unit tests can't prove: constraints, cascades, JSONB, ordering."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from db_models import DiaryEntryModel, PhotoModel, UserModel
from services.db_services import (
    create_diary_entry_service,
    get_diary_entry_by_id,
    list_diary_entries_service,
)


async def _count(db, model) -> int:
    return (await db.execute(select(func.count()).select_from(model))).scalar_one()


async def test_deleting_user_cascades_to_photos_and_entries(db_session, seed):
    user = await db_session.get(UserModel, seed["a"])
    await db_session.delete(user)
    await db_session.commit()

    assert await _count(db_session, PhotoModel) == 0
    assert await _count(db_session, DiaryEntryModel) == 0


async def test_duplicate_email_is_rejected(db_session, seed):
    db_session.add(UserModel(user_id="someone-else", email=seed["a_email"], role="user"))
    with pytest.raises(IntegrityError):
        await db_session.commit()


async def test_entry_jsonb_context_round_trips(db_session, seed):
    location = {"city": "Seoul", "country": "KR", "coords": [37.56, 126.97]}
    weather = {"description": "light rain", "temp_c": 12.5}
    created = await create_diary_entry_service(
        db_session,
        seed["a"],
        {"content": "Rainy night", "filePath": "user-a/x.png", "location": location, "weather": weather},
    )
    db_session.expunge_all()  # force a real read from Postgres, not the identity map

    fetched = await get_diary_entry_by_id(db_session, created["entryId"], seed["a"])

    assert fetched["location"] == location
    assert fetched["weather"] == weather


async def test_list_entries_is_scoped_to_user_and_newest_first(db_session, seed):
    now = datetime.now(timezone.utc)
    db_session.add_all(
        [
            DiaryEntryModel(entry_id="a-new", user_id=seed["a"], file_path="f", content="new", created_at=now + timedelta(minutes=1)),
            DiaryEntryModel(entry_id="b-1", user_id=seed["b"], file_path="f", content="B's"),
        ]
    )
    await db_session.commit()

    entries = await list_diary_entries_service(db_session, user_id=seed["a"])

    assert [e["entryId"] for e in entries] == ["a-new", seed["entry"]]
