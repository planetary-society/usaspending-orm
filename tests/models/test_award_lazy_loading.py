"""
Tests for Award property behavior when initialized from search results.

This file tests that Award objects initialized from a search result (which has
a flat structure and a subset of fields) can correctly populate their properties
without triggering a full API fetch for details, and that a fetch is only
triggered when a property not present in the search result is accessed.
"""

from __future__ import annotations

import gc
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from datetime import date
from threading import Barrier, Event
from typing import Any, Callable
from unittest.mock import Mock
from weakref import ref

import pytest

from tests.mocks import MockUSASpendingClient
from tests.model_contracts import expected_date
from tests.utils import assert_decimal_equal
from usaspending.exceptions import APIError, DetachedInstanceError
from usaspending.models import Award, Location, PeriodOfPerformance, Recipient


@pytest.mark.parametrize("route", ["direct", "explicit", "implicit"])
def test_award_detail_routes_agree(
    mock_usa_client: MockUSASpendingClient,
    contract_fixture_data: dict[str, Any],
    search_results_contracts_data: list[dict[str, Any]],
    route: str,
) -> None:
    detail = contract_fixture_data
    award_id = detail["generated_unique_award_id"]
    row = next(
        row for row in search_results_contracts_data if row["generated_internal_id"] == award_id
    )
    endpoint = f"/awards/{award_id}/"
    mock_usa_client.set_response(endpoint, detail)
    if route == "direct":
        award = mock_usa_client.awards.find_by_generated_id(award_id)
    else:
        mock_usa_client.mock_award_search([row])
        award = mock_usa_client.awards.search().contracts().first()
        assert award.piid == row["Award ID"]
        projected = award.awarding_agency
        assert projected.code == row["Awarding Agency Code"]
        assert mock_usa_client.get_request_count(endpoint) == 0
        if route == "implicit":
            assert award.subaward_count == detail["subaward_count"]
        else:
            award.fetch_all_details()
        assert award.awarding_agency is not projected
    award.fetch_all_details()
    assert_decimal_equal(award.award_amount, detail["total_obligation"])
    assert award.total_obligation == award.award_amount
    assert (
        award.awarding_agency.abbreviation
        == detail["awarding_agency"]["toptier_agency"]["abbreviation"]
    )
    assert mock_usa_client.get_request_count(endpoint) == 1
    mock_usa_client.close()
    assert award.recipient.raw["recipient_uei"] == detail["recipient"]["recipient_uei"]
    assert award.funding_agency.name == detail["funding_agency"]["toptier_agency"]["name"]


def test_projected_null_loads_detail(
    mock_usa_client: MockUSASpendingClient, contract_fixture_data: dict[str, Any]
) -> None:
    award_id = contract_fixture_data["generated_unique_award_id"]
    endpoint = f"/awards/{award_id}/"
    mock_usa_client.mock_award_search([{"generated_internal_id": award_id, "NAICS": None}])
    mock_usa_client.set_response(endpoint, contract_fixture_data)
    award = mock_usa_client.awards.search().contracts().first()
    assert award.naics_code == contract_fixture_data["naics_hierarchy"]["base_code"]["code"]
    assert mock_usa_client.get_request_count(endpoint) == 1


def test_detail_null_is_final(mock_usa_client: MockUSASpendingClient) -> None:
    award_id = "CONT_AWD_X_1234_-NONE-_-NONE-"
    endpoint = f"/awards/{award_id}/"
    mock_usa_client.mock_award_search([{"generated_internal_id": award_id, "NAICS": None}])
    mock_usa_client.set_response(endpoint, {"naics_hierarchy": None})
    award = mock_usa_client.awards.search().contracts().first()
    assert award.naics_code is None
    assert award.naics_code is None
    assert mock_usa_client.get_request_count(endpoint) == 1


def test_search_period_and_place_fill_from_one_detail_load(
    mock_usa_client: MockUSASpendingClient,
    contract_fixture_data: dict[str, Any],
    search_results_contracts_data: list[dict[str, Any]],
) -> None:
    row = search_results_contracts_data[0]
    award_id = row["generated_internal_id"]
    endpoint = f"/awards/{award_id}/"
    address_line = "105 JESSUP HALL"
    detail_place = {**contract_fixture_data["place_of_performance"], "address_line1": address_line}
    detail = {**contract_fixture_data, "place_of_performance": detail_place}
    mock_usa_client.mock_award_search([row])
    mock_usa_client.set_response(endpoint, detail)
    award = mock_usa_client.awards.search().contracts().first()

    period = award.period_of_performance
    place = award.place_of_performance
    repr(period), repr(place)
    assert period.start_date == expected_date(row["Start Date"])
    assert place.state_code == row["Primary Place of Performance"]["state_code"]
    assert mock_usa_client.get_request_count(endpoint) == 0

    detail_period = contract_fixture_data["period_of_performance"]
    assert period.potential_end_date == expected_date(detail_period["potential_end_date"])
    assert place.address_line1 == "105 Jessup Hall"
    assert mock_usa_client.get_request_count(endpoint) == 1


def test_search_period_fill_needs_an_open_client(
    mock_usa_client: MockUSASpendingClient, search_results_contracts_data: list[dict[str, Any]]
) -> None:
    row = search_results_contracts_data[0]
    mock_usa_client.mock_award_search([row])
    award = mock_usa_client.awards.search().contracts().first()
    period = award.period_of_performance
    mock_usa_client.close()

    assert period.start_date == expected_date(row["Start Date"])
    with pytest.raises(DetachedInstanceError):
        _ = period.potential_end_date


@pytest.mark.parametrize("value", [None, 0])
def test_detail_amount_overrides_projected_value(
    mock_usa_client: MockUSASpendingClient, value: int | None
) -> None:
    award_id = "CONT_AWD_X_1234_-NONE-_-NONE-"
    mock_usa_client.mock_award_search([{"generated_internal_id": award_id, "Award Amount": 7}])
    mock_usa_client.set_response(f"/awards/{award_id}/", {"total_obligation": value})
    award = mock_usa_client.awards.search().contracts().first()
    assert award.award_amount == 7
    award.fetch_all_details()
    assert award.award_amount == award.total_obligation == value
    assert award.raw["Award Amount"] == 7


def test_award_deepcopy_gets_independent_detail_lock(
    mock_usa_client: MockUSASpendingClient,
) -> None:
    import copy

    award = Award("CONT_AWD_X_1234_-NONE-_-NONE-", mock_usa_client)
    clone = copy.deepcopy(award)
    assert type(clone) is type(award)
    assert clone.raw == award.raw
    assert clone.raw is not award.raw
    assert clone._detail_lock is not award._detail_lock


def test_idv_child_fields_are_local(
    mock_usa_client: MockUSASpendingClient, load_fixture: Callable
) -> None:
    from usaspending.models import IDV

    data = load_fixture("awards/idv_awards.json")
    mock_usa_client.set_response("/idvs/awards/", data)
    child = IDV("parent", mock_usa_client).child_awards.first()
    mock_usa_client.forbid_requests()
    row = data["results"][0]
    assert child.id == row["award_id"]
    assert_decimal_equal(child.award_amount, row["obligated_amount"])
    assert child.start_date == expected_date(row["period_of_performance_start_date"])
    assert child.end_date == expected_date(row["period_of_performance_current_end_date"])
    assert child.awarding_agency.name == row["awarding_agency"]
    assert child.funding_agency.slug == row["funding_agency_slug"]
    assert child.type_description == row["award_type"]


def test_inflight_recipient_projection_cannot_replace_loaded_detail(
    mock_usa_client: MockUSASpendingClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    award = Award(
        {"generated_internal_id": "example", "Recipient Name": "Projected"}, mock_usa_client
    )
    mock_usa_client.set_response("/awards/example/", {"recipient": {"recipient_name": "Detail"}})
    created, loading, release = Event(), Event(), Event()
    project = Recipient._from_search_result

    def pause_projection(*args: Any) -> Recipient:
        child = project(*args)
        created.set()
        assert release.wait(5)
        return child

    def load() -> None:
        loading.set()
        award.fetch_all_details()

    monkeypatch.setattr(Recipient, "_from_search_result", staticmethod(pause_projection))
    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(lambda: award.recipient)
        try:
            assert created.wait(5)
            detail = workers.submit(load)
            assert loading.wait(5)
            with pytest.raises(TimeoutError):
                detail.result(timeout=0.05)
        finally:
            release.set()
        assert first.result().name == "Projected"
        detail.result()
    assert award.recipient.name == "Detail"


def test_concurrent_detail_reads_share_request(
    mock_usa_client: MockUSASpendingClient, contract_fixture_data: dict[str, Any]
) -> None:
    award_id = contract_fixture_data["generated_unique_award_id"]
    endpoint = f"/awards/{award_id}/"
    mock_usa_client.set_response(endpoint, contract_fixture_data)
    mock_usa_client.simulate_rate_limit(delay=0.02)
    award = Award(award_id, mock_usa_client)
    ready = Barrier(2)

    def read_count() -> int:
        ready.wait(timeout=5)
        return award.subaward_count

    with ThreadPoolExecutor(max_workers=2) as workers:
        readers = [workers.submit(read_count) for _ in range(2)]
        assert [reader.result() for reader in readers] == [
            contract_fixture_data["subaward_count"]
        ] * 2
    assert mock_usa_client.get_request_count(endpoint) == 1


def test_reattach_rebuilds_cached_award_relationship(
    mock_usa_client: MockUSASpendingClient, contract_fixture_data: dict[str, Any]
) -> None:
    award = Award(contract_fixture_data, mock_usa_client)
    original = award.recipient
    mock_usa_client.close()
    with MockUSASpendingClient() as replacement:
        award.reattach(replacement)
        replacement.set_response(f"/recipient/{original.recipient_id}/", {"total_transactions": 2})
        assert award.recipient.total_transactions == 2
        with pytest.raises(DetachedInstanceError):
            _ = original.total_transactions


def test_first_embedded_read_after_client_collection(contract_fixture_data: dict[str, Any]) -> None:
    client = MockUSASpendingClient()
    award_id = contract_fixture_data["generated_unique_award_id"]
    endpoint = f"/awards/{award_id}/"
    client.set_response(endpoint, contract_fixture_data)
    award = client.awards.find_by_generated_id(award_id)
    original = ref(client)
    del client
    gc.collect()
    assert original() is None
    recipient = award.recipient
    assert recipient.uei == contract_fixture_data["recipient"]["recipient_uei"]
    assert (
        award.awarding_agency.name
        == contract_fixture_data["awarding_agency"]["toptier_agency"]["name"]
    )
    with pytest.raises(DetachedInstanceError):
        _ = recipient.total_transactions
    with MockUSASpendingClient() as replacement:
        replacement.set_response(f"/recipient/{recipient.recipient_id}/", {"total_transactions": 3})
        award.reattach(replacement, recursive=True)
        assert recipient.total_transactions == 3


@pytest.mark.parametrize(
    ("generated_id", "field"), [("ASST_NON_X_080", "fain"), ("ASST_AGG_X_080", "uri")]
)
def test_typed_assistance_identifier_uses_local_reference(
    mock_usa_client: MockUSASpendingClient, generated_id: str, field: str
) -> None:
    mock_usa_client.mock_award_search([{"generated_internal_id": generated_id, "Award ID": "X"}])
    award = mock_usa_client.awards.search().grants().first()
    mock_usa_client.forbid_requests()
    assert getattr(award, field) == "X"
    assert "X" in repr(award)


def test_direct_idv_classifications_use_nested_details(
    mock_usa_client: MockUSASpendingClient, idv_fixture_data: dict[str, Any]
) -> None:
    award_id = idv_fixture_data["generated_unique_award_id"]
    mock_usa_client.set_response(f"/awards/{award_id}/", idv_fixture_data)
    idv = mock_usa_client.awards.find_by_generated_id(award_id)
    mock_usa_client.forbid_requests()
    for kind in ("naics", "psc"):
        for field in ("code", "description"):
            assert (
                getattr(idv, f"{kind}_{field}")
                == idv_fixture_data[f"{kind}_hierarchy"]["base_code"][field]
            )


def test_id_only_loan_first_amount_uses_resolved_subtype(
    mock_usa_client: MockUSASpendingClient, loan_fixture_data: dict[str, Any]
) -> None:
    award_id = loan_fixture_data["generated_unique_award_id"]
    endpoint = f"/awards/{award_id}/"
    mock_usa_client.set_response(endpoint, loan_fixture_data)
    loan = Award(award_id, mock_usa_client)
    assert_decimal_equal(loan.award_amount, loan_fixture_data["total_loan_value"])
    mock_usa_client.forbid_requests()
    assert_decimal_equal(loan.total_obligation, loan_fixture_data["total_obligation"])
    assert loan.cfda_number == loan_fixture_data["cfda_info"][0]["cfda_number"]


def test_detail_fetch_replaces_cached_search_dates(mock_usa_client, monkeypatch):
    award = Award(
        {"generated_unique_award_id": "CONT_AWD_TEST", "Start Date": "2020-01-01"}, mock_usa_client
    )
    original_period = award.period_of_performance
    fetch = Mock(
        return_value={
            "period_of_performance": {
                "start_date": "2020-01-01",
                "end_date": "2025-09-30",
                "potential_end_date": "2030-09-30",
            }
        }
    )
    monkeypatch.setattr(award, "_fetch_details", fetch)
    award.fetch_all_details()
    period = award.period_of_performance
    assert period is not original_period
    assert award.end_date == date(2025, 9, 30)
    assert period.potential_end_date == date(2030, 9, 30)
    award.fetch_all_details()
    assert award.period_of_performance is period
    assert fetch.call_count == 1
    mock_usa_client.close()
    assert award.end_date == date(2025, 9, 30)


def test_failed_detail_fetch_keeps_dates_and_retries(mock_usa_client, monkeypatch):
    award = Award(
        {"generated_unique_award_id": "CONT_AWD_TEST", "Start Date": "2020-01-01"}, mock_usa_client
    )
    period = award.period_of_performance
    monkeypatch.setattr(
        award,
        "_fetch_details",
        Mock(
            side_effect=[
                APIError("Unavailable", 503),
                {"period_of_performance": {"start_date": "2020-01-01", "end_date": "2025-09-30"}},
            ]
        ),
    )
    with pytest.raises(APIError):
        award.fetch_all_details()
    assert award.period_of_performance is period
    award.fetch_all_details()
    assert award.end_date == date(2025, 9, 30)


class BaseTestAwardLazyLoading:
    """
    A mixin class for testing lazy loading from search results.
    Subclasses must provide SEARCH_RESULT_FIXTURE_NAME and DETAIL_FIXTURE_NAME.
    """

    AWARD_MODEL = Award  # These tests should work with the base Award model
    SEARCH_RESULT_FIXTURE_NAME = None
    DETAIL_FIXTURE_NAME = None

    @pytest.fixture
    def search_results_data(self, request):
        """Loads the search results fixture data for the specific award type."""
        if not self.SEARCH_RESULT_FIXTURE_NAME:
            pytest.skip("Test class not configured with SEARCH_RESULT_FIXTURE_NAME")
        return request.getfixturevalue(self.SEARCH_RESULT_FIXTURE_NAME)

    @pytest.fixture
    def detail_fixture_data(self, request):
        """Loads the detail fixture data for the specific award type."""
        if not self.DETAIL_FIXTURE_NAME:
            pytest.skip("Test class not configured with DETAIL_FIXTURE_NAME")
        return request.getfixturevalue(self.DETAIL_FIXTURE_NAME)

    @pytest.fixture
    def award_from_search(self, mock_usa_client, search_results_data):
        """Creates an Award object from the first search result."""
        award = self.AWARD_MODEL(search_results_data[0], mock_usa_client)
        # Mock _fetch_details to ensure it's not called unless we want it to be
        award._fetch_details = Mock(return_value=None)
        return award

    def test_basic_properties_no_fetch(self, award_from_search, search_results_data):
        """Test that basic properties work correctly without triggering a fetch."""
        award = award_from_search
        search_result = search_results_data[0]

        assert award.award_identifier == search_result["Award ID"]
        assert award.description.lower() == search_result["Description"].lower()
        assert_decimal_equal(award.award_amount, search_result["Award Amount"])
        assert_decimal_equal(award.total_obligation, search_result["Award Amount"])
        assert award.recipient_uei == search_result["Recipient UEI"]
        assert_decimal_equal(award.total_outlay, search_result["Total Outlays"])

        award._fetch_details.assert_not_called()

    def test_complex_properties_no_fetch(self, award_from_search):
        """Test that complex object properties are built from search results without fetching."""
        award = award_from_search

        # Recipient
        recipient = award.recipient
        assert isinstance(recipient, Recipient)
        assert isinstance(recipient.name, str)
        assert recipient.location is not None
        assert isinstance(recipient.location, Location)

        # Place of Performance
        pop = award.place_of_performance
        assert isinstance(pop, Location)

        # Period of Performance
        period = award.period_of_performance
        assert isinstance(period, PeriodOfPerformance)

        award._fetch_details.assert_not_called()

    def test_recipient_stub_no_recipient_level_fetch(self, award_from_search, search_results_data):
        """Test that accessing pre-loaded fields on the Recipient stub does not trigger
        a Recipient-level fetch (i.e., no call to /recipient/{id}/ endpoint).

        This catches an N+1 query bug: the Award search result contains recipient data
        in flat fields (e.g. 'Recipient Name', 'Recipient UEI'), and those should be
        accessible on the Recipient stub without triggering a separate API call.
        """
        award = award_from_search
        search_result = search_results_data[0]

        # Access recipient - this constructs the stub from flat search fields
        recipient = award.recipient
        assert recipient is not None

        # Mock _fetch_details on the Recipient stub AFTER construction
        recipient._fetch_details = Mock(return_value=None)

        # Access pre-loaded fields -- none should trigger a recipient-level fetch
        assert recipient.name is not None
        assert recipient.recipient_id is not None
        assert recipient.uei == search_result.get("Recipient UEI")

        # Location was directly assigned from "Recipient Location" dict
        loc = recipient.location
        assert isinstance(loc, Location)
        assert loc.state_code is not None

        # Verify no Recipient-level fetch was triggered
        recipient._fetch_details.assert_not_called()

        # Also verify no Award-level fetch was triggered
        award._fetch_details.assert_not_called()

    def test_recipient_stub_null_fields_no_fetch(self, award_from_search, search_results_data):
        """A null the search row reports for the recipient is final.

        The recipient inside an award holds award-time data, a different scope
        from its /recipient/{id}/ profile, and the null is real (DUNS is
        deprecated), so reading it neither loads the profile nor the award.
        """
        award = award_from_search
        search_result = search_results_data[0]
        assert search_result.get("Recipient DUNS Number") is None

        recipient = award.recipient
        assert recipient is not None
        recipient._fetch_details = Mock(return_value=None)

        assert recipient.duns is None
        recipient._fetch_details.assert_not_called()
        award._fetch_details.assert_not_called()

    def test_lazy_load_triggers_fetch(self, award_from_search, detail_fixture_data):
        """Test that accessing a property not in search results triggers a fetch."""
        award = award_from_search
        # Replace the mock to return the detailed fixture data
        award._fetch_details = Mock(return_value=detail_fixture_data)

        # This property is not in the search results, so it should trigger a fetch
        assert award.subaward_count == detail_fixture_data["subaward_count"]

        award._fetch_details.assert_called_once()

        # Accessing another lazy-loaded property should not trigger another fetch
        assert_decimal_equal(
            award.total_subaward_amount, detail_fixture_data["total_subaward_amount"]
        )
        award._fetch_details.assert_called_once()


class TestContractLazyLoading(BaseTestAwardLazyLoading):
    """Tests lazy loading for Contract awards."""

    SEARCH_RESULT_FIXTURE_NAME = "search_results_contracts_data"
    DETAIL_FIXTURE_NAME = "contract_fixture_data"


class TestGrantLazyLoading(BaseTestAwardLazyLoading):
    """Tests lazy loading for Grant awards."""

    SEARCH_RESULT_FIXTURE_NAME = "search_results_grants_data"
    DETAIL_FIXTURE_NAME = "grant_fixture_data"


class TestIDVLazyLoading(BaseTestAwardLazyLoading):
    """Tests lazy loading for IDV awards."""

    SEARCH_RESULT_FIXTURE_NAME = "search_results_idvs_data"
    DETAIL_FIXTURE_NAME = "idv_fixture_data"


class TestFetchAllDetails:
    """Test the fetch_all_details() method for eager loading."""

    @pytest.fixture
    def award_with_mock_fetch(self, mock_usa_client, search_results_contracts_data):
        """Create an Award with a mocked _fetch_details method."""
        award = Award(search_results_contracts_data[0], mock_usa_client)
        award._fetch_details = Mock(return_value={"extra": "data"})
        return award

    def test_fetch_all_details_calls_ensure_details(self, award_with_mock_fetch):
        """Test that fetch_all_details() triggers lazy loading."""
        assert not award_with_mock_fetch._details_fetched

        award_with_mock_fetch.fetch_all_details()

        assert award_with_mock_fetch._details_fetched
        award_with_mock_fetch._fetch_details.assert_called_once()

    def test_fetch_all_details_idempotent(self, award_with_mock_fetch):
        """Test that calling fetch_all_details() multiple times is safe."""
        award_with_mock_fetch.fetch_all_details()
        award_with_mock_fetch.fetch_all_details()
        award_with_mock_fetch.fetch_all_details()

        # Should only fetch once
        award_with_mock_fetch._fetch_details.assert_called_once()

    def test_fetch_all_details_updates_data(self, mock_usa_client, search_results_contracts_data):
        """Test that fetch_all_details() updates model data."""
        award = Award(search_results_contracts_data[0], mock_usa_client)
        award._fetch_details = Mock(return_value={"new_field": "new_value"})

        initial_keys = set(award._data.keys())
        award.fetch_all_details()

        assert "new_field" in award._data
        assert award._data["new_field"] == "new_value"
        # Original keys should still be present
        assert all(key in award._data for key in initial_keys)
