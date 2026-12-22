import unittest
from datetime import date, timedelta

from app.core.config import Settings
from scripts.seed import (
    Booking, CallbackRequest, HotelInfo, RoomType, TableType, check_inventory, fixtures,
)


class FoundationTests(unittest.TestCase):
    def test_url(self):
        for scheme in ("postgres", "postgresql", "postgresql+asyncpg"):
            settings = Settings(database_url=f"{scheme}://localhost/demo?sslmode=require")
            url = settings.postgres_url()
            self.assertEqual(url.drivername, "postgresql+asyncpg")
            self.assertEqual(url.query["ssl"], "require")

    def test_fixtures(self):
        today = date.today()
        data = fixtures(today)
        later = fixtures(today + timedelta(days=1))
        for model, count in ((HotelInfo, 1), (RoomType, 4), (TableType, 4),
                             (Booking, 35), (CallbackRequest, 5)):
            ids = {r["id"] for r in data[model]}
            self.assertEqual(len(ids), count)
            self.assertEqual(ids, {r["id"] for r in later[model]})
        hotel = data[HotelInfo][0]
        categories = {r["id"]: r for m in (RoomType, TableType) for r in data[m]}
        limits = {key: row["total_count"] for key, row in categories.items()}
        rows = [Booking(**r) for r in data[Booking]]
        self.assertEqual(len({r.booking_reference for r in rows}), 35)
        self.assertEqual(sum(r.booking_type == "room" for r in rows), 20)
        for row in rows:
            category = categories[row.room_type_id or row.table_type_id]
            self.assertLessEqual(row.guest_count, row.quantity * category["capacity"])
            self.assertGreater(row.end_time, row.start_time)
            if row.booking_type == "room":
                nights = (row.end_time.date() - row.start_time.date()).days
                self.assertEqual(row.total_amount, nights * row.quantity * category["rate_per_night"])
            else:
                self.assertEqual(row.total_amount, 0)
                self.assertGreaterEqual(row.start_time.time(), hotel["restaurant_opening_time"])
                self.assertLessEqual(row.end_time.time(), hotel["restaurant_closing_time"])
                self.assertEqual(row.end_time - row.start_time, timedelta(minutes=90))
        peaks = check_inventory(rows, limits)
        for model in (RoomType, TableType):
            full = [peaks[r["id"]] == r["total_count"] for r in data[model]]
            self.assertIn(True, full)
            self.assertIn(False, full)
        for row in rows:
            row.status = "confirmed"
        with self.assertRaises(ValueError):
            check_inventory(rows, limits)
