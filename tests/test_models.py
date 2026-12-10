"""Unit tests for Shippo models."""

from datetime import UTC, datetime

import pytest

from altissimo.shippo_tracking.models import (
    ShippoLocation,
    ShippoTrackingDetail,
    ShippoTrackingEvent,
    ShippoTrackingResponse,
    ShippoTrackingStatusEnum,
    ShippoWebhookEvent,
)

pytestmark = pytest.mark.unit


class TestShippoTrackingStatusEnum:
    """Tests for ShippoTrackingStatusEnum."""

    def test_all_expected_values(self):
        values = {e.value for e in ShippoTrackingStatusEnum}
        assert "PRE_TRANSIT" in values
        assert "TRANSIT" in values
        assert "DELIVERED" in values
        assert "RETURNED" in values
        assert "FAILURE" in values
        assert "UNKNOWN" in values


class TestShippoLocation:
    """Tests for ShippoLocation model."""

    def test_minimal_construction(self):
        loc = ShippoLocation()
        assert loc.city is None
        assert loc.state is None

    def test_full_construction(self):
        loc = ShippoLocation(city="Boston", state="MA", zip="02101", country="US")
        assert loc.city == "Boston"
        assert loc.zip == "02101"

    def test_extra_fields_allowed(self):
        loc = ShippoLocation(city="Boston", extra_field="value")
        assert loc.city == "Boston"


class TestShippoTrackingEvent:
    """Tests for ShippoTrackingEvent model."""

    def test_construction(self):
        event = ShippoTrackingEvent(
            status="TRANSIT",
            substatus={"code": "package_accepted"},
            status_details="Accepted.",
            status_date="2026-03-18T10:00:00Z",
        )
        assert event.status == "TRANSIT"
        assert event.substatus.code == "package_accepted"


class TestShippoTrackingResponse:
    """Tests for ShippoTrackingResponse model."""

    def test_construction_with_history(self, sample_tracking_response):
        assert sample_tracking_response.carrier == "usps"
        assert sample_tracking_response.tracking_number == "9400111899223456789012"
        assert len(sample_tracking_response.tracking_history) == 2
        assert sample_tracking_response.tracking_status.status == "TRANSIT"

    def test_empty_history(self):
        resp = ShippoTrackingResponse(carrier="fedex", tracking_number="123")
        assert resp.tracking_history == []
        assert resp.tracking_status is None


class TestShippoWebhookEvent:
    """Tests for the webhook event model."""

    def test_construction(self):
        event = ShippoWebhookEvent(event="track_updated", data={"carrier": "usps"})
        assert event.event == "track_updated"
        assert event.data["carrier"] == "usps"

    def test_extra_fields_allowed(self):
        event = ShippoWebhookEvent(event="track_updated", data={}, extra="value")
        assert event.event == "track_updated"


class TestShippoTrackingDetail:
    """Tests for the persistence model."""

    def test_minimal_construction(self):
        detail = ShippoTrackingDetail(
            id="TRACK123",
            tracking_number="TRACK123",
            carrier="usps",
        )
        assert detail.tracking_number == "TRACK123"
        assert detail.carrier == "usps"
        assert detail.status is None
        assert detail.tracking_events == []
        assert detail.created_at is not None

    def test_id_defaults_to_tracking_number(self):
        # Regression: _validate_id was never registered as a validator, so id
        # stayed None and firedantic saved each record under a random document ID.
        detail = ShippoTrackingDetail(tracking_number="TRACK123", carrier="usps")
        assert detail.id == "TRACK123"

    def test_explicit_id_is_kept(self):
        detail = ShippoTrackingDetail(id="custom", tracking_number="TRACK123", carrier="usps")
        assert detail.id == "custom"

    def test_update_from_response(self, sample_tracking_response):
        detail = ShippoTrackingDetail(
            id="9400111899223456789012",
            tracking_number="9400111899223456789012",
            carrier="usps",
        )
        detail.update_from_response(sample_tracking_response)

        assert detail.status == "TRANSIT"
        assert detail.substatus.code == "package_arrived"
        assert detail.eta == datetime(2026, 3, 21, 18, 0, tzinfo=UTC)
        assert len(detail.tracking_events) == 2
        assert detail.updated_at is not None

    def test_update_preserves_tracking_number(self, sample_tracking_response):
        detail = ShippoTrackingDetail(
            id="9400111899223456789012",
            tracking_number="9400111899223456789012",
            carrier="usps",
            status="PRE_TRANSIT",
        )
        detail.update_from_response(sample_tracking_response)

        assert detail.tracking_number == "9400111899223456789012"
        assert detail.carrier == "usps"
        assert detail.status == "TRANSIT"


class TestTrackingEventOrder:
    """tracking_events are always oldest-first, as Shippo's tracking_history is."""

    @staticmethod
    def _event(day: int | None, status: str = "TRANSIT") -> dict:
        return {"status": status, "status_date": None if day is None else datetime(2025, 8, day, tzinfo=UTC)}

    def test_newest_first_events_are_sorted_on_load(self):
        """Regression: records copied from the USPS/FedEx APIs stored events newest-first."""
        detail = ShippoTrackingDetail(
            tracking_number="T1",
            carrier="usps",
            tracking_events=[self._event(26, "DELIVERED"), self._event(25), self._event(23, "PRE_TRANSIT")],
        )
        assert [e.status for e in detail.tracking_events] == ["PRE_TRANSIT", "TRANSIT", "DELIVERED"]

    def test_mixed_order_and_undated_events(self):
        detail = ShippoTrackingDetail(
            tracking_number="T2",
            carrier="usps",
            tracking_events=[self._event(25), self._event(None, "UNKNOWN"), self._event(24), self._event(26)],
        )
        assert [e.status_date.day if e.status_date else None for e in detail.tracking_events] == [None, 24, 25, 26]

    def test_already_oldest_first_is_unchanged(self):
        events = [self._event(23, "PRE_TRANSIT"), self._event(25), self._event(26, "DELIVERED")]
        detail = ShippoTrackingDetail(tracking_number="T3", carrier="usps", tracking_events=events)
        assert [e.status for e in detail.tracking_events] == ["PRE_TRANSIT", "TRANSIT", "DELIVERED"]

    def test_update_from_response_sorts_history(self, sample_tracking_response):
        sample_tracking_response.tracking_history.reverse()
        detail = ShippoTrackingDetail(tracking_number="T4", carrier="usps")
        detail.update_from_response(sample_tracking_response)
        dates = [e.status_date for e in detail.tracking_events]
        assert dates == sorted(dates)
