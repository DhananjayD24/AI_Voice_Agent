import pytest

from app.services import catalog
from scripts import refresh_catalog


@pytest.mark.asyncio
async def test_checked_public_export_survives_replace_failure(tmp_path, monkeypatch):
    path = tmp_path / "hotel.json"
    snapshot = await refresh_catalog.fetch()
    refresh_catalog.publish(snapshot, path)
    before = path.read_bytes()
    assert catalog.Catalog.model_validate_json(before) == snapshot
    assert set(snapshot.model_dump()) == {"hotel", "room_types", "table_types"}
    assert b"customer_phone" not in before and b"booking_reference" not in before

    def fail(*args):
        raise PermissionError

    monkeypatch.setattr(refresh_catalog.os, "replace", fail)
    snapshot.hotel.name = "New property"
    with pytest.raises(PermissionError):
        refresh_catalog.publish(snapshot, path)
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]
