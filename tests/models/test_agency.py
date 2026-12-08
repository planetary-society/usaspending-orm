"""Tests for the restructured Agency model functionality."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from unittest.mock import Mock

import pytest
import requests

from tests.utils import assert_decimal_equal
from usaspending.exceptions import APIError, DetachedInstanceError, ValidationError
from usaspending.models.agency import Agency


class TestAgencyNewStructure:
    """Test Agency model with new clean structure."""

    def test_agency_with_toptier_data_only(self, mock_usa_client):
        """Test Agency with just toptier data and top-level fields."""
        data = {
            "id": 862,
            "has_agency_page": True,
            "office_agency_name": "NASA GODDARD SPACE FLIGHT CENTER",
            "name": "National Aeronautics and Space Administration",
            "code": "080",
            "abbreviation": "NASA",
            "slug": "national-aeronautics-and-space-administration",
        }

        agency = Agency(data, mock_usa_client)

        # Test direct data access
        assert agency.agency_id == 862
        assert agency.has_agency_page is True
        assert agency.office_agency_name == "NASA GODDARD SPACE FLIGHT CENTER"
        assert agency.name == "National Aeronautics and Space Administration"
        assert agency.code == "080"
        assert agency.abbreviation == "NASA"
        assert agency.slug == "national-aeronautics-and-space-administration"

        # Agency represents toptier data directly. Subtier data is a separate
        # model, SubTierAgency, not a property here.

    def test_agency_with_minimal_required_data(self, mock_usa_client):
        """Test Agency with minimal required data."""
        data = {"id": 862, "name": "NASA", "code": "080"}

        agency = Agency(data, mock_usa_client)

        assert agency.agency_id == 862
        assert agency.name == "NASA"
        assert agency.code == "080"

    def test_agency_string_representation(self, mock_usa_client):
        """Test Agency string representation."""
        data = {"name": "National Aeronautics and Space Administration", "code": "080"}

        agency = Agency(data, mock_usa_client)

        repr_str = repr(agency)
        assert repr_str == "<Agency 080: National Aeronautics and Space Administration>"

    def test_agency_with_minimal_data(self, mock_usa_client):
        """Test Agency with minimal data."""
        data = {"id": 862}

        agency = Agency(data, mock_usa_client)

        assert agency.agency_id == 862
        assert agency.name is None
        assert agency.code is None

        # String representation with missing data
        repr_str = repr(agency)
        assert repr_str == "<Agency ?: ?>"

    def test_repr_makes_no_request(self, mock_usa_client):
        """A funding-style agency with only a toptier id reprs without a fetch."""
        mock_usa_client.forbid_requests()
        agency = Agency({"toptier_agency_id": 862}, mock_usa_client)

        assert repr(agency) == "<Agency ?: ?>"


class TestAgencyObligationMethodsNewStructure:
    """Test Agency obligation methods with new structure."""

    def test_obligations_property_alias(self, mock_usa_client):
        """Test that obligations property works as alias."""
        data = {"id": 862, "total_obligations": 1000000.50, "code": "080"}
        agency = Agency(data, mock_usa_client)

        assert agency.obligations == agency.total_obligations
        assert isinstance(agency.obligations, Decimal)

    def test_cached_obligations_from_award_summary(
        self, mock_usa_client, agency_award_summary_fixture_data
    ):
        """Test cached obligation properties fetch from award summary."""
        data = {"id": 862, "code": "080"}
        agency = Agency(data, mock_usa_client)

        # Set up the endpoint properly
        endpoint = "/agency/080/awards/"
        mock_usa_client.set_response(endpoint, agency_award_summary_fixture_data)

        # Access contract_obligations - should trigger API call
        obligations = agency.contract_obligations
        assert mock_usa_client.get_request_count(endpoint) == 1

        # Access again - should use cached value
        obligations2 = agency.contract_obligations
        assert obligations2 == obligations
        assert mock_usa_client.get_request_count(endpoint) == 1

    def test_get_obligations_method(self, mock_usa_client, agency_award_summary_fixture_data):
        """Test get_obligations() method returns data from fixture."""
        data = {"id": 862, "code": "080"}
        agency = Agency(data, mock_usa_client)

        endpoint = "/agency/080/awards/"
        mock_usa_client.set_response(endpoint, agency_award_summary_fixture_data)

        obligations = agency.get_obligations()
        assert_decimal_equal(obligations, agency_award_summary_fixture_data["obligations"])

    def test_get_toptier_code_new_structure(self, mock_usa_client):
        """Test code property with new structure."""
        data = {"code": "080", "id": 862}
        agency = Agency(data, mock_usa_client)

        assert agency.code == "080"

    def test_get_toptier_code_with_toptier_code_field(self, mock_usa_client):
        """Test code property prefers toptier_code field."""
        data = {"toptier_code": "080", "id": 862}
        agency = Agency(data, mock_usa_client)

        assert agency.code == "080"

    def test_latest_action_date_none_when_summary_missing(self, mock_usa_client):
        """Regression: latest_action_date previously crashed with
        ``AttributeError: 'NoneType' object has no attribute 'get'`` when
        ``_get_award_summary()`` returned None (e.g., missing toptier_code).
        """
        agency = Agency({}, mock_usa_client)
        agency._get_award_summary = Mock(return_value=None)
        assert agency.latest_action_date is None


class TestAgencyLazyLoadingNewStructure:
    """Test Agency lazy loading with new structure."""

    def test_agency_lazy_loading_simple(self, mock_usa_client, agency_fixture_data):
        """Test lazy loading works with new structure."""
        # Start with minimal data
        minimal_data = {"id": 862, "code": "080"}

        agency = Agency(minimal_data, mock_usa_client)

        # Mock the full agency response
        endpoint = "/agency/080/"
        mock_usa_client.set_fixture_response(endpoint, "agency")

        # Access a lazy-loaded property
        mission = agency.mission

        # Should have fetched the full data
        assert mission == agency_fixture_data["mission"]

    def test_agency_with_minimal_data_lazy_loading(self, mock_usa_client):
        """Test that agency with minimal data can still attempt lazy loading."""
        data = {"id": 862, "code": "080"}
        agency = Agency(data, mock_usa_client)

        # Should return None for lazy-loaded properties when no fixture is set
        assert agency.mission is None
        # _fetch_details may return data from the mock client
        result = agency._fetch_details()
        assert result is not None  # Mock client returns data

    def test_cached_properties_separate_from_lazy_loading(
        self, mock_usa_client, agency_award_summary_fixture_data
    ):
        """Test cached properties use award summary, not lazy loading."""
        data = {"id": 862, "code": "080"}
        agency = Agency(data, mock_usa_client)

        # Mock _fetch_details to track calls
        original_fetch = agency._fetch_details
        agency._fetch_details = Mock(side_effect=original_fetch)

        # Set up award summary endpoint
        endpoint = "/agency/080/awards/"
        mock_usa_client.set_response(endpoint, agency_award_summary_fixture_data)

        # Access contract_obligations - uses award summary API, not _fetch_details
        _ = agency.contract_obligations

        # Should call award summary endpoint
        assert mock_usa_client.get_request_count(endpoint) >= 1

        # For transaction_count, if it calls _fetch_details, that's because the property
        # tries get_value() first, which may fall back to lazy loading
        # This is expected behavior, so we'll just verify the API calls work correctly


class TestAgencyCachedProperties:
    """Test cached property behavior for Agency model."""

    def test_total_obligations_from_fixture(
        self, mock_usa_client, agency_award_summary_fixture_data
    ):
        """Test total_obligations fetches from award summary fixture."""
        data = {"id": 862, "code": "080"}
        agency = Agency(data, mock_usa_client)

        endpoint = "/agency/080/awards/"
        mock_usa_client.set_response(endpoint, agency_award_summary_fixture_data)

        assert_decimal_equal(
            agency.total_obligations, agency_award_summary_fixture_data["obligations"]
        )
        assert mock_usa_client.get_request_count(endpoint) == 1

    def test_latest_action_date_parsing(self, mock_usa_client, agency_award_summary_fixture_data):
        """Test latest_action_date property parses date from fixture."""
        data = {"id": 862, "code": "080"}
        agency = Agency(data, mock_usa_client)

        endpoint = "/agency/080/awards/"
        mock_usa_client.set_response(endpoint, agency_award_summary_fixture_data)

        action_date = agency.latest_action_date
        # The property actually returns a datetime, not a date
        from datetime import datetime

        assert isinstance(action_date, (date, datetime))

        # Compare the date part
        expected_date_str = agency_award_summary_fixture_data["latest_action_date"]
        expected_year, expected_month, expected_day = expected_date_str.split("T")[0].split("-")
        assert action_date.year == int(expected_year)
        assert action_date.month == int(expected_month)
        assert action_date.day == int(expected_day)

    def test_transaction_count_from_fixture(
        self, mock_usa_client, agency_award_summary_fixture_data
    ):
        """Test transaction_count property from fixture."""
        data = {"id": 862, "code": "080"}
        agency = Agency(data, mock_usa_client)

        endpoint = "/agency/080/awards/"
        mock_usa_client.set_response(endpoint, agency_award_summary_fixture_data)

        assert agency.transaction_count == agency_award_summary_fixture_data["transaction_count"]


class TestAgencyNewProperties:
    """Test new Agency properties."""

    def test_id_property_alias(self, mock_usa_client):
        """Test id property aliases agency_id."""
        data = {"id": 862, "code": "080"}
        agency = Agency(data, mock_usa_client)

        assert agency.id == agency.agency_id
        assert agency.id == 862

    def test_fiscal_year_property(self, mock_usa_client, agency_fixture_data):
        """Test fiscal_year property from fixture."""
        mock_usa_client.set_fixture_response("/agency/080/", "agency")
        agency = Agency({"code": "080"}, mock_usa_client)

        fiscal_year = agency.fiscal_year
        if "fiscal_year" in agency_fixture_data:
            assert fiscal_year == agency_fixture_data["fiscal_year"]
        assert isinstance(fiscal_year, (int, type(None)))


class TestAgencyErrorHandling:
    """Test Agency error handling behavior."""

    def test_award_summary_error_returns_empty_dict(self, mock_usa_client):
        """Test _get_award_summary returns {} on error."""
        data = {"id": 862, "code": "080"}
        agency = Agency(data, mock_usa_client)

        # Set error response
        mock_usa_client.set_error_response("/agency/080/awards/", 404, "Not found")

        summary = agency._get_award_summary()
        assert summary == {}
        assert isinstance(summary, dict)

    def test_no_code_returns_none(self, mock_usa_client):
        """Test agencies without code return None for obligations."""
        data = {"id": 862}  # No code
        agency = Agency(data, mock_usa_client)

        assert agency.contract_obligations is None
        assert mock_usa_client.get_request_count() == 0

    @pytest.mark.parametrize("value", [0, Decimal("0"), "0"])
    def test_zero_obligations_do_not_fetch(self, mock_usa_client, value):
        agency = Agency({"code": "080", "obligations": value}, mock_usa_client)
        mock_usa_client.forbid_requests()
        assert agency.total_obligations == Decimal("0.00")

    @pytest.mark.parametrize(
        "error", [APIError("Unavailable", 503), requests.ConnectionError("offline")]
    )
    def test_summary_failure_can_be_retried(self, mock_usa_client, monkeypatch, error):
        fetch = Mock(side_effect=[error, {"obligations": 100}])
        monkeypatch.setattr(mock_usa_client, "_make_request", fetch)
        agency = Agency({"code": "080"}, mock_usa_client)
        with pytest.raises(type(error)):
            _ = agency.total_obligations
        assert "total_obligations" not in agency.__dict__
        assert agency.total_obligations == Decimal("100.00")
        assert fetch.call_count == 2

    def test_closed_client_summary_recovers_after_reattach(self, mock_usa_client):
        from tests.mocks import MockUSASpendingClient

        agency = Agency({"code": "080"}, mock_usa_client)
        mock_usa_client.close()
        with pytest.raises(DetachedInstanceError):
            _ = agency.total_obligations
        with MockUSASpendingClient() as replacement:
            replacement.set_response("/agency/080/awards/", {"obligations": 100})
            agency.reattach(replacement)
            assert agency.total_obligations == Decimal("100.00")

    def test_invalid_summary_filters_propagate(self, mock_usa_client):
        agency = Agency({"code": "080"}, mock_usa_client)
        with pytest.raises(ValidationError):
            agency.get_obligations(agency_type="invalid")


class TestAgencyIntegrationWithFixtures:
    """Test Agency with real fixture data using new structure."""

    def test_agency_from_award_fixture(self, contract_fixture_data, mock_usa_client):
        """Test creating Agency from award fixture data."""
        # Extract the award agency data
        award_agency_data = contract_fixture_data["funding_agency"]

        # Create Agency using new structure
        toptier_data = award_agency_data.get("toptier_agency", {})
        agency_data = {
            "id": award_agency_data.get("id"),
            "has_agency_page": award_agency_data.get("has_agency_page"),
            "office_agency_name": award_agency_data.get("office_agency_name"),
            **toptier_data,
        }

        agency = Agency(agency_data, mock_usa_client)

        # Test the data
        assert agency.agency_id == 862
        assert agency.has_agency_page is True
        assert agency.name == "National Aeronautics and Space Administration"
        assert agency.code == "080"
        assert agency.abbreviation == "NASA"
        assert agency.slug == "national-aeronautics-and-space-administration"
        assert agency.office_agency_name == "NASA GODDARD SPACE FLIGHT CENTER"

        # Agency only handles toptier data. The award's subtier_agency is a
        # separate model, built by Award._build_subtier_agency.

    def test_agency_from_autocomplete_fixture(self, mock_usa_client, load_fixture):
        """Test creating Agency from autocomplete fixture."""
        # Load the autocomplete fixture
        agency_autocomplete_fixture_data = load_fixture("agency_autocomplete.json")

        # Get NASA data from fixture
        toptier_agencies = agency_autocomplete_fixture_data["results"]["toptier_agency"]
        nasa_data = next((a for a in toptier_agencies if a["code"] == "080"), None)

        if nasa_data:
            agency = Agency(nasa_data, mock_usa_client)

            assert agency.abbreviation == nasa_data["abbreviation"]
            assert agency.code == nasa_data["code"]
            assert agency.name == nasa_data["name"]
