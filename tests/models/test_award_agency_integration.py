"""Tests for Award model integration with restructured Agency."""

from __future__ import annotations

import pytest

from tests.mocks import ResponseBuilder
from usaspending.models.agency import Agency
from usaspending.models.award import Award
from usaspending.models.subtier_agency import SubTierAgency


class TestAwardAgencyIntegration:
    """Test Award model integration with Agency structure."""

    def test_awards_query(self, mock_usa_client):
        """Test that AwardsSearch can be initiated from Agency."""
        # This test ensures that the AwardsSearch can be initiated from an Agency instance
        # without raising errors. We won't execute the search, just ensure the chaining works.
        agency_data = {
            "id": 862,
            "has_agency_page": True,
            "office_agency_name": "NASA GODDARD SPACE FLIGHT CENTER",
            "name": "National Aeronautics and Space Administration",
            "code": "080",
            "abbreviation": "NASA",
            "slug": "national-aeronautics-and-space-administration",
        }

        agency = Agency(agency_data, mock_usa_client)

        # Attempt to create an AwardsSearch filtered by this agency
        awards_search = agency.awards

        # Ensure we get an AwardsSearch instance (type check)
        from usaspending.queries.awards_search import AwardsSearch

        assert isinstance(awards_search, AwardsSearch)

        filters = awards_search._aggregate_filters()
        assert "agencies" in filters
        assert (
            filters.get("agencies")[0].get("name")
            == "National Aeronautics and Space Administration"
        )

    def test_award_funding_agency_structure(self, mock_usa_client, contract_fixture_data):
        """Test funding_agency property with Agency structure."""
        award = Award(contract_fixture_data, mock_usa_client)

        funding_agency = award.funding_agency

        # Should be an Agency instance
        assert isinstance(funding_agency, Agency)

        # Should have toptier data
        assert funding_agency.has_agency_page is True
        assert funding_agency.name == "National Aeronautics and Space Administration"
        assert funding_agency.code == "080"
        assert funding_agency.abbreviation == "NASA"
        assert funding_agency.slug == "national-aeronautics-and-space-administration"
        assert funding_agency.office_agency_name == "NASA GODDARD SPACE FLIGHT CENTER"

        # Test that we can get subtier data via Award's subtier properties
        funding_subtier = award.funding_subtier_agency
        assert isinstance(funding_subtier, SubTierAgency)
        assert funding_subtier.code == "8000"
        assert funding_subtier.name == "National Aeronautics and Space Administration"
        assert funding_subtier.abbreviation == "NASA"

    def test_award_awarding_agency_structure(self, mock_usa_client, contract_fixture_data):
        """Test awarding_agency property with Agency structure."""
        award = Award(contract_fixture_data, mock_usa_client)

        awarding_agency = award.awarding_agency

        # Should be an Agency instance
        assert isinstance(awarding_agency, Agency)

        # Should have toptier data
        assert awarding_agency.name == "National Aeronautics and Space Administration"
        assert awarding_agency.code == "080"
        assert awarding_agency.abbreviation == "NASA"

        # Test that we can get subtier data via Award's subtier properties
        awarding_subtier = award.awarding_subtier_agency
        assert isinstance(awarding_subtier, SubTierAgency)
        assert awarding_subtier.code == "8000"

    def test_award_subtier_agency_properties(self, mock_usa_client, contract_fixture_data):
        """Test subtier agency properties on Award."""
        award = Award(contract_fixture_data, mock_usa_client)

        # Test funding subtier agency
        funding_subtier = award.funding_subtier_agency
        assert isinstance(funding_subtier, SubTierAgency)
        assert funding_subtier.code == "8000"
        assert funding_subtier.name == "National Aeronautics and Space Administration"
        assert funding_subtier.abbreviation == "NASA"
        assert funding_subtier.agency_id == contract_fixture_data["funding_agency"]["id"]

        # Test awarding subtier agency
        awarding_subtier = award.awarding_subtier_agency
        assert isinstance(awarding_subtier, SubTierAgency)
        assert awarding_subtier.code == "8000"
        assert awarding_subtier.name == "National Aeronautics and Space Administration"
        assert awarding_subtier.abbreviation == "NASA"

    def test_award_agencies_are_separate_instances(self, mock_usa_client, contract_fixture_data):
        """Test that funding and awarding agencies are separate instances."""
        award = Award(contract_fixture_data, mock_usa_client)

        funding_agency = award.funding_agency
        awarding_agency = award.awarding_agency

        # Should be different instances even if they have the same data
        assert funding_agency is not awarding_agency

        # But should have the same data
        assert funding_agency.code == awarding_agency.code
        assert funding_agency.name == awarding_agency.name

    def test_award_agency_consistency(self, mock_usa_client, contract_fixture_data):
        """Test consistency between agency and subtier_agency properties."""
        award = Award(contract_fixture_data, mock_usa_client)

        # Test that funding and awarding agencies have consistent data
        funding_agency = award.funding_agency
        awarding_agency = award.awarding_agency

        # Should have the same toptier data (since it's the same agency in this fixture)
        assert funding_agency.code == awarding_agency.code
        assert funding_agency.name == awarding_agency.name
        assert funding_agency.abbreviation == awarding_agency.abbreviation

        # Test that subtier agencies also have consistent data
        funding_subtier = award.funding_subtier_agency
        awarding_subtier = award.awarding_subtier_agency

        # Should have the same subtier data (since it's the same agency in this fixture)
        assert funding_subtier.code == awarding_subtier.code
        assert funding_subtier.name == awarding_subtier.name
        assert funding_subtier.abbreviation == awarding_subtier.abbreviation

    def test_award_with_missing_agency_data(self, mock_usa_client):
        """Test award with missing agency data."""
        # Minimal award data without agency info
        minimal_data = {
            "id": 111952974,
            "generated_unique_award_id": "CONT_AWD_80GSFC18C0008_8000_-NONE-_-NONE-",
            "category": "contract",
            "type": "D",
        }

        award = Award(minimal_data, mock_usa_client)

        # Should return None for missing agencies
        assert award.funding_agency is None
        assert award.awarding_agency is None
        assert award.funding_subtier_agency is None
        assert award.awarding_subtier_agency is None

    def test_award_agencies_with_search_results_structure(
        self, mock_usa_client, search_results_contracts_data
    ):
        """Test agency loading with flat search results data structure."""
        # Use the first contract from search results fixture
        search_results_data = search_results_contracts_data[0]

        award = Award(search_results_data, mock_usa_client)

        # Test funding agency
        funding_agency = award.funding_agency
        assert isinstance(funding_agency, Agency)
        assert funding_agency.name == search_results_data["Funding Agency"]
        assert funding_agency.code == search_results_data["Funding Agency Code"]
        assert funding_agency.has_agency_page is None

        # Test awarding agency
        awarding_agency = award.awarding_agency
        assert isinstance(awarding_agency, Agency)
        assert awarding_agency.name == search_results_data["Awarding Agency"]
        assert awarding_agency.code == search_results_data["Awarding Agency Code"]
        assert awarding_agency.has_agency_page is bool(search_results_data["agency_slug"])

        # Test subtier agencies
        funding_subtier = award.funding_subtier_agency
        assert isinstance(funding_subtier, SubTierAgency)
        assert funding_subtier.name == search_results_data["Funding Sub Agency"]
        assert funding_subtier.abbreviation is None

        awarding_subtier = award.awarding_subtier_agency
        assert isinstance(awarding_subtier, SubTierAgency)
        assert awarding_subtier.name == search_results_data["Awarding Sub Agency"]
        assert awarding_subtier.abbreviation is None

        # Verify no lazy-loading API calls were made since we have complete flat agency data
        assert mock_usa_client.get_request_count() == 0

    def test_award_agencies_with_comprehensive_flat_data_structure(
        self, mock_usa_client, search_results_contracts_data
    ):
        """Test agency loading with comprehensive flat data structure (has both funding and awarding agency data)."""
        # Use the second contract from search results fixture to get different data from the first test
        search_data = search_results_contracts_data[1]

        award = Award(search_data, mock_usa_client)

        # Test funding agency (should work with comprehensive data)
        funding_agency = award.funding_agency
        assert isinstance(funding_agency, Agency)
        assert funding_agency.name == search_data["Funding Agency"]
        assert funding_agency.code == search_data["Funding Agency Code"]
        assert "abbreviation" not in funding_agency.raw

        # Test awarding agency (should work)
        awarding_agency = award.awarding_agency
        assert isinstance(awarding_agency, Agency)
        assert awarding_agency.name == search_data["Awarding Agency"]
        assert awarding_agency.code == search_data["Awarding Agency Code"]
        assert "abbreviation" not in awarding_agency.raw

        # Test subtier agencies
        funding_subtier = award.funding_subtier_agency
        assert isinstance(funding_subtier, SubTierAgency)
        assert funding_subtier.name == search_data["Funding Sub Agency"]
        assert funding_subtier.abbreviation is None

        awarding_subtier = award.awarding_subtier_agency
        assert isinstance(awarding_subtier, SubTierAgency)
        assert awarding_subtier.name == search_data["Awarding Sub Agency"]
        assert awarding_subtier.abbreviation is None

        # Verify no lazy-loading API calls were made since we have comprehensive flat agency data
        assert mock_usa_client.get_request_count() == 0

    def test_search_row_agency_lazy_loads_unreported_fields(
        self, mock_usa_client, search_results_contracts_data, agency_fixture_data
    ):
        """Fields a search row does not report load once from the agency record."""
        search_data = search_results_contracts_data[0]
        assert "funding_agency_id" not in search_data
        endpoint = f"/agency/{search_data['Funding Agency Code']}/"
        mock_usa_client.set_fixture_response(endpoint, "agency")

        award = Award(search_data, mock_usa_client)
        funding_agency = award.funding_agency

        assert mock_usa_client.get_request_count(endpoint) == 0
        assert funding_agency.abbreviation == agency_fixture_data["abbreviation"]
        assert funding_agency.id == agency_fixture_data["agency_id"]
        assert mock_usa_client.get_request_count(endpoint) == 1

    def test_search_row_null_uei_loads_award_detail(
        self, mock_usa_client, search_results_contracts_data, contract_fixture_data
    ):
        """A null search-row UEI is award-time data, read from the award detail."""
        search_data = {**search_results_contracts_data[0], "Recipient UEI": None}
        endpoint = f"/awards/{search_data['generated_internal_id']}/"
        mock_usa_client.set_response(endpoint, contract_fixture_data)

        award = Award(search_data, mock_usa_client)

        assert award.recipient_uei == contract_fixture_data["recipient"]["recipient_uei"]
        assert mock_usa_client.get_request_count(endpoint) == 1
        assert mock_usa_client.get_request_count() == 1

    def test_agency_loading_priority_nested_over_flat(self, mock_usa_client, contract_fixture_data):
        """Test that nested agency data takes priority over flat fields."""
        # Use contract fixture data as base and add conflicting flat fields
        mixed_data = contract_fixture_data.copy()
        mixed_data.update(
            {
                # Flat fields (should be ignored when nested exists)
                "Funding Agency": "Different Agency Name",
                "Funding Agency Code": "999",
            }
        )

        award = Award(mixed_data, mock_usa_client)
        funding_agency = award.funding_agency

        # Should use nested data from fixture, not flat fields
        expected_funding_agency = contract_fixture_data["funding_agency"]
        expected_toptier = expected_funding_agency["toptier_agency"]

        assert funding_agency.name == expected_toptier["name"]
        assert funding_agency.code == expected_toptier["code"]  # Should be from fixture, not 999
        assert funding_agency.abbreviation == expected_toptier["abbreviation"]
        assert award.funding_subtier_agency.agency_id == expected_funding_agency["id"]
        assert funding_agency.has_agency_page == expected_funding_agency["has_agency_page"]
        assert funding_agency.office_agency_name == expected_funding_agency["office_agency_name"]

        # Verify no lazy-loading API calls were made since we have complete nested agency data
        assert mock_usa_client.get_request_count() == 0


class TestAgencyIdentity:
    """``Agency.agency_id`` is the toptier agency's ID however the Agency was built.

    The fixtures are an award by a subtier (National Institutes of Health) of a
    department (Department of Health and Human Services). The award detail's
    ``awarding_agency.id`` is the subtier's agency ID; the search row's
    ``awarding_agency_id`` and the agency record's ``agency_id`` are the
    department's.
    """

    @pytest.fixture
    def detail(self, load_fixture):
        return load_fixture("awards/grant_subtier_agency.json")

    @pytest.fixture
    def search_row(self, load_fixture):
        return load_fixture("awards/search_results_grant_subtier_agency.json")["results"][0]

    @pytest.fixture
    def agency_record(self, load_fixture):
        return load_fixture("agency_department.json")

    @pytest.fixture
    def agency_endpoint(self, mock_usa_client, agency_record):
        endpoint = f"/agency/{agency_record['toptier_code']}/"
        mock_usa_client.set_response(endpoint, agency_record)
        return endpoint

    def test_fixtures_report_different_ids(self, detail, search_row, agency_record):
        """Guard the premise: the subtier's ID is not the department's."""
        assert detail["awarding_agency"]["subtier_agency"]["name"] != agency_record["name"]
        assert detail["awarding_agency"]["id"] != agency_record["agency_id"]
        assert search_row["awarding_agency_id"] == agency_record["agency_id"]

    @pytest.mark.parametrize("side", ["awarding", "funding"])
    def test_detail_agency_id_is_the_toptier_agency_id(
        self, mock_usa_client, detail, agency_record, agency_endpoint, side
    ):
        award = Award(detail, mock_usa_client)

        assert getattr(award, f"{side}_agency").agency_id == agency_record["agency_id"]
        assert mock_usa_client.get_request_count(agency_endpoint) == 1

    @pytest.mark.parametrize("side", ["awarding", "funding"])
    def test_detail_subtier_keeps_the_award_agency_id(self, mock_usa_client, detail, side):
        award = Award(detail, mock_usa_client)
        mock_usa_client.forbid_requests()

        subtier = getattr(award, f"{side}_subtier_agency")
        assert subtier.agency_id == detail[f"{side}_agency"]["id"]

    def test_search_row_agency_id_is_local(self, mock_usa_client, search_row):
        award = Award(search_row, mock_usa_client)
        mock_usa_client.forbid_requests()

        assert award.awarding_agency.agency_id == search_row["awarding_agency_id"]
        assert award.awarding_subtier_agency.agency_id is None

    def test_search_row_null_funding_agency_id_loads(
        self, mock_usa_client, search_row, agency_record, agency_endpoint
    ):
        """spending_by_award reports a requested ``funding_agency_id`` as null on every row."""
        award = Award({**search_row, "funding_agency_id": None}, mock_usa_client)

        assert award.funding_agency.agency_id == agency_record["agency_id"]
        assert mock_usa_client.get_request_count(agency_endpoint) == 1

    def test_detail_and_search_and_record_agree(
        self, mock_usa_client, detail, search_row, agency_record, agency_endpoint
    ):
        from usaspending.queries.agency_query import AgencyQuery

        record = AgencyQuery(mock_usa_client).find_by_id(agency_record["toptier_code"])
        from_detail = Award(detail, mock_usa_client).awarding_agency
        from_search = Award(search_row, mock_usa_client).awarding_agency

        assert from_detail.agency_id == from_search.agency_id == record.agency_id
        assert from_detail.id == from_detail.agency_id

    @pytest.mark.parametrize("side", ["awarding", "funding"])
    def test_funding_row_agency_id_is_the_toptier_agency_id(
        self, mock_usa_client, load_fixture, agency_record, agency_endpoint, side
    ):
        from usaspending.models.funding import Funding

        row = load_fixture("awards/award_funding_subtier_agency.json")["results"][0]
        mock_usa_client.set_response(
            "/bulk_download/list_agencies/",
            ResponseBuilder.agency_list_response(
                {
                    "toptier_agency_id": row[f"{side}_toptier_agency_id"],
                    "toptier_code": agency_record["toptier_code"],
                }
            ),
        )
        funding = Funding(row, mock_usa_client)

        assert getattr(funding, f"{side}_agency_id") == row[f"{side}_agency_id"]
        assert getattr(funding, f"{side}_agency").agency_id == agency_record["agency_id"]
        assert mock_usa_client.get_request_count(agency_endpoint) == 1


class TestIDVChildAwardAgency:
    """Child rows supply agency names, database IDs, and profile slugs."""

    def _child_award(self, mock_usa_client, load_fixture):
        from usaspending.queries.idv_child_awards import IDVChildAwardsSearch

        fixture = load_fixture("awards/idv_awards.json")
        query = IDVChildAwardsSearch(mock_usa_client, "CONT_IDV_NNK14MA75C_8000")
        return query._transform_result(fixture["results"][0])

    @pytest.mark.parametrize("side", ["funding", "awarding"])
    def test_child_agency_is_local(self, mock_usa_client, load_fixture, side):
        child = self._child_award(mock_usa_client, load_fixture)
        mock_usa_client.forbid_requests()
        agency = getattr(child, f"{side}_agency")
        assert agency.name == child.raw[f"{side}_agency"]
        assert agency.slug == child.raw[f"{side}_agency_slug"]
        assert getattr(child, f"{side}_subtier_agency") is None

    @pytest.mark.parametrize("side", ["funding", "awarding"])
    def test_child_agency_id_is_not_the_row_subtier_id(self, mock_usa_client, load_fixture, side):
        """A child row's agency ID is its subtier's, and it names no toptier code.

        So the Agency has no toptier ID of its own to report or load.
        """
        child = self._child_award(mock_usa_client, load_fixture)
        mock_usa_client.forbid_requests()
        agency = getattr(child, f"{side}_agency")

        assert agency.code is None
        assert agency.agency_id is None
        assert child.raw[f"{side}_agency_id"] is not None

    def test_child_agency_after_detail_has_a_code(
        self, mock_usa_client, load_fixture, contract_fixture_data
    ):
        """Once the child's detail loads, its agency is the detail's toptier agency."""
        child = self._child_award(mock_usa_client, load_fixture)
        mock_usa_client.set_response(
            f"/awards/{child.generated_unique_award_id}/", contract_fixture_data
        )

        child.fetch_all_details()

        toptier = contract_fixture_data["awarding_agency"]["toptier_agency"]
        assert child.awarding_agency.code == toptier["code"]

    def test_invalid_agency_type_raises_validation_error(self, mock_usa_client):
        """Invalid parameters raise ValidationError, matching the query layer."""
        from usaspending.exceptions import ValidationError

        award = Award(
            {"generated_unique_award_id": "CONT_AWD_X_8000_-NONE-_-NONE-"}, mock_usa_client
        )

        with pytest.raises(ValidationError, match="Invalid agency_type"):
            award._load_agency_data("bogus")
