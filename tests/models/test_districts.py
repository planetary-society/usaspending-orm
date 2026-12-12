"""District boundaries depend on the endpoint, even for the same award and address."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from unittest.mock import Mock

import pytest

from tests.mocks.mock_client import MockUSASpendingClient
from tests.mocks.response_builder import ResponseBuilder
from usaspending.exceptions import APIError, DetachedInstanceError, HTTPError
from usaspending.models.award import Award
from usaspending.models.recipient import Recipient
from usaspending.models.subaward import SubAward
from usaspending.models.transaction import Transaction

SEARCH = MockUSASpendingClient.Endpoints.AWARD_SEARCH
ID = "CONT_AWD_W91QF018P0056_9700_-NONE-_-NONE-"
DETAIL = MockUSASpendingClient.Endpoints.AWARD_DETAIL.format(award_id=ID)


@pytest.fixture
def recorded(mock_usa_client, load_fixture):
    """Location fields recorded for one contract, with its detail response mocked."""
    data = load_fixture("awards/districts.json")
    mock_usa_client.set_response(DETAIL, data["detail"])
    return data


@pytest.fixture
def pair(mock_usa_client, recorded):
    """The recorded contract with its search response mocked as well."""
    mock_usa_client.mock_award_search([recorded["search"]])
    return recorded


def district(location):
    """Format a recorded location independently of the model under test."""
    return f"{location['state_code']}-{location['congressional_code']}"


@pytest.fixture
def original(recorded):
    """The district search recorded, which the fixture shares between both locations."""
    search = recorded["search"]
    expected = district(search["Primary Place of Performance"])
    assert expected == district(search["Recipient Location"])
    return expected


@pytest.fixture
def current(recorded, original):
    """The district detail recorded, which differs from the search district."""
    detail = recorded["detail"]
    expected = district(detail["place_of_performance"])
    assert expected == district(detail["recipient"]["location"]) != original
    return expected


def locations(award):
    return award.place_of_performance, award.recipient.location


@pytest.mark.parametrize("first", ["address", "recipient", "performance", "detail"])
def test_search_shares_detail_and_keeps_both_versions(
    mock_usa_client, pair, original, current, first
):
    award = mock_usa_client.awards.search().contracts().first()
    pop, recipient = locations(award)
    for location in (pop, recipient):
        assert location.district == location.district_original == original
        assert location.congressional_code_original == original.split("-")[1]
        repr(location)
    assert mock_usa_client.get_request_count() == 1

    if first == "address":
        assert pop.address_line1 is None
    elif first == "detail":
        award.fetch_all_details()
    elif first == "recipient":
        assert recipient.district_current == current
    else:
        assert pop.district_current == current
    assert mock_usa_client.get_request_count(DETAIL) == 1
    mock_usa_client.close()

    assert pop.district == recipient.district == original
    fresh = locations(award)
    assert all(loc.district == current for loc in fresh)
    for location in (pop, recipient, *fresh):
        assert location.congressional_code_current == current.split("-")[1]
        assert location.district_current == current
        assert location.district_original == original
    assert mock_usa_client.get_request_count() == 2


def test_profile_cannot_replace_award_location(mock_usa_client, pair, original, current):
    award = mock_usa_client.awards.search().contracts().first()
    recipient = award.recipient
    recipient._fetch_details = Mock(
        return_value={
            "total_transactions": 9,
            "location": {"state_code": "NY", "congressional_code": "01"},
        }
    )
    assert recipient.total_transactions == 9
    assert recipient.location.district_original == original
    assert recipient.location.district_current == current
    assert recipient.location.state_code == current.split("-")[0]
    assert mock_usa_client.get_request_count(DETAIL) == 1


def test_direct_lookup_searches_once_without_changing_raw(mock_usa_client, pair, original, current):
    award = mock_usa_client.awards.find_by_generated_id(ID)
    before = deepcopy(award.raw)
    pop, recipient = locations(award)
    assert pop.district_current == recipient.district_current == current
    award.fetch_all_details()
    assert mock_usa_client.get_request_count() == 1
    assert recipient.district_original == original
    assert pop.congressional_code_original == original.split("-")[1]
    assert mock_usa_client.get_request_count() == 2
    payload = mock_usa_client.get_last_request(SEARCH)["json"]
    assert payload["filters"] == {
        "award_type_codes": [pair["detail"]["type"]],
        "award_ids": [pair["detail"]["piid"]],
    }
    assert payload["fields"] == ["Award ID", "Recipient Location", "Primary Place of Performance"]
    assert award.raw == before
    assert pop.to_dict() == before["place_of_performance"]
    assert recipient.raw == before["recipient"]["location"]


def test_reverse_lookup_checks_generated_id_and_handles_limit(
    mock_usa_client, pair, original, client_config
):
    wrong = {
        **pair["search"],
        "generated_internal_id": "CONT_AWD_W91QF018P0056_1234_-NONE-_-NONE-",
        "Recipient Location": {"state_code": "ME", "congressional_code": "02"},
    }
    mock_usa_client.mock_award_search([wrong, pair["search"]], page_size=1)
    award = mock_usa_client.awards.find_by_generated_id(ID)
    client_config(default_result_limit=1)
    with pytest.raises(APIError, match="default_result_limit"):
        _ = award.recipient.location.district_original
    client_config(default_result_limit=2)
    assert award.recipient.location.district_original == original
    assert award.place_of_performance.district_original == original
    assert mock_usa_client.get_request_count(SEARCH) == 3
    payload = mock_usa_client.get_last_request(SEARCH)["json"]
    assert payload["page"] == 2
    assert payload["last_record_unique_id"] and payload["last_record_sort_value"]


@pytest.mark.parametrize("cursor", [7, "7"])
def test_reverse_lookup_follows_each_page_cursor(mock_usa_client, recorded, original, cursor):
    other = {**recorded["search"], "generated_internal_id": "other"}

    def page(rows, number, has_next):
        return ResponseBuilder.paginated_response(
            rows, number, has_next, metadata={"last_record_unique_id": cursor * number}
        )

    mock_usa_client.add_response_sequence(
        SEARCH,
        [page([other], 1, True), page([other], 2, True), page([recorded["search"]], 3, False)],
    )
    award = mock_usa_client.awards.find_by_generated_id(ID)
    assert award.recipient.location.district_original == original
    payload = mock_usa_client.get_last_request(SEARCH)["json"]
    assert payload["page"] == 3
    assert payload["last_record_unique_id"] == cursor * 2


def test_reverse_lookup_loads_a_missing_type(mock_usa_client, pair, original):
    partial = {key: value for key, value in pair["detail"].items() if key != "type"}
    award = Award(partial, mock_usa_client)
    assert award.recipient.location.district_original == original
    assert mock_usa_client.get_request_count(DETAIL) == 1
    assert mock_usa_client.get_request_count(SEARCH) == 1


def test_absent_match_is_final_for_both_locations(mock_usa_client, pair, current):
    mock_usa_client.mock_award_search([{**pair["search"], "generated_internal_id": "other"}])
    award = mock_usa_client.awards.find_by_generated_id(ID)
    for location in locations(award):
        assert location.district_original is None
        assert location.district_current == current
    assert mock_usa_client.get_request_count(SEARCH) == 1


def test_transient_errors_are_retryable(mock_usa_client, pair, original):
    award = mock_usa_client.awards.find_by_generated_id(ID)
    mock_usa_client.set_response(SEARCH, {}, status_code=503)
    with pytest.raises(HTTPError):
        _ = award.place_of_performance.district_original
    mock_usa_client.clear_error_response(SEARCH)
    assert award.recipient.location.district_original == original
    assert mock_usa_client.get_request_count(SEARCH) == 2


@pytest.mark.parametrize(
    "page",
    [
        {"results": []},
        {"results": [{"generated_internal_id": "other"}], "page_metadata": {"hasNext": True}},
        {"results": [{"Award ID": "W91QF018P0056"}], "page_metadata": {"hasNext": False}},
    ],
)
def test_incomplete_search_is_not_cached(mock_usa_client, recorded, original, page):
    mock_usa_client.set_response(SEARCH, page)
    award = mock_usa_client.awards.find_by_generated_id(ID)
    with pytest.raises(APIError):
        _ = award.recipient.location.district_original
    mock_usa_client.mock_award_search([recorded["search"]])
    assert award.place_of_performance.district_original == original


@pytest.mark.parametrize(
    ("generated_id", "type_code", "field", "identifier"),
    [
        ("ASST_AGG_ABC_123_080", "06", "uri", "ABC_123"),
        ("ASST_NON_UM1NS118922_075", "F002", "fain", "UM1NS118922"),
        ("CONT_IDV_80JSC019C0012_8000", "IDV_B_B", "piid", "80JSC019C0012"),
    ],
)
def test_reverse_lookup_uses_display_identifier(
    mock_usa_client, generated_id, type_code, field, identifier
):
    award = Award(
        {
            "generated_unique_award_id": generated_id,
            "type": type_code,
            field: identifier,
            "recipient": {"location": {"state_code": "CA"}},
        },
        mock_usa_client,
    )
    assert award.recipient.location.district_original is None
    assert mock_usa_client.get_last_request(SEARCH)["json"]["filters"] == {
        "award_type_codes": [type_code],
        "award_ids": [identifier],
    }


def test_missing_original_is_final_and_detail_failure_can_retry(mock_usa_client, pair, current):
    row = pair["search"]
    row["Recipient Location"]["congressional_code"] = None
    award = Award(row, mock_usa_client)
    recipient = award.recipient.location
    assert recipient.district_original is None
    assert mock_usa_client.get_request_count() == 0
    mock_usa_client.set_response(DETAIL, {}, status_code=503)
    with pytest.raises(HTTPError):
        _ = recipient.district_current
    mock_usa_client.clear_error_response(DETAIL)
    assert recipient.district_current == current
    assert award.recipient.location.congressional_code_original is None
    assert mock_usa_client.get_request_count(DETAIL) == 2
    assert mock_usa_client.get_request_count(SEARCH) == 0


@pytest.mark.parametrize("direct", [False, True])
def test_concurrent_access_shares_one_load(mock_usa_client, pair, original, current, direct):
    award = (
        mock_usa_client.awards.find_by_generated_id(ID)
        if direct
        else mock_usa_client.awards.search().contracts().first()
    )
    field, expected = ("district_original", original) if direct else ("district_current", current)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda loc: getattr(loc, field), locations(award) * 8))
    assert results == [expected] * 16
    assert mock_usa_client.get_request_count() == 2


def test_detached_reverse_lookup_then_reattach(mock_usa_client, pair, original, current):
    award = mock_usa_client.awards.find_by_generated_id(ID)
    pop = award.place_of_performance
    mock_usa_client.close()
    assert pop.district_current == current
    with pytest.raises(DetachedInstanceError):
        _ = pop.district_original
    other = type(mock_usa_client)()
    other.mock_award_search([pair["search"]])
    award.reattach(other)
    assert pop.district_original == original
    other.close()
    assert award.recipient.location.district_original == original


def test_original_multi_district_with_null_current(mock_usa_client, load_fixture):
    search = load_fixture("awards/search_results_grant_subtier_agency.json")["results"][0]
    detail = load_fixture("awards/grant_subtier_agency.json")
    mock_usa_client.set_response(f"/awards/{search['generated_internal_id']}/", detail)
    award = Award(search, mock_usa_client)
    pop = award.place_of_performance
    assert pop.district_original == district(search["Primary Place of Performance"])
    assert detail["place_of_performance"]["congressional_code"] is None
    assert pop.district_current is None
    assert award.place_of_performance.congressional_code_current is None
    assert (
        award.recipient.location.district_original
        == award.recipient.location.district_current
        == district(search["Recipient Location"])
        == district(detail["recipient"]["location"])
    )
    assert mock_usa_client.get_request_count() == 1


def test_sources_never_mix_state_or_code(mock_usa_client):
    award = Award(
        {
            "Primary Place of Performance": {"state_code": "CA", "congressional_code": None},
            "place_of_performance": {"state_code": "AK", "congressional_code": "00"},
            "Recipient Location": {"state_code": "IA", "congressional_code": "01"},
            "recipient": {"location": {"congressional_code": "03"}},
        },
        mock_usa_client,
    )
    pop, recipient = locations(award)
    assert pop.district_original is None
    assert pop.district_current == "AK-00"
    assert recipient.district_original == "IA-01"
    assert recipient.district_current == "03"
    assert mock_usa_client.get_request_count() == 0


def test_unavailable_districts_do_not_issue_requests(mock_usa_client):
    award = Award(
        {
            "place_of_performance": {"state_code": None},
            "recipient": {"location": {"location_country_code": "CAN"}},
        },
        mock_usa_client,
    )
    assert award.place_of_performance is None
    location = award.recipient.location
    assert location.district_current is location.district_original is None
    profile = Recipient(
        {"location": {"state_code": "IA", "congressional_code": "01"}}, mock_usa_client
    )
    assert profile.location.district == "IA-01"
    assert profile.location.district_original is profile.location.district_current is None
    assert mock_usa_client.get_request_count() == 0


def test_transaction_and_subaward_only_report_original(mock_usa_client):
    data = {"state_code": "IA", "congressional_code": "01"}
    transaction = Transaction({"Recipient Location": data, "Primary Place of Performance": data})
    subaward = SubAward(
        {"Sub-Recipient Location": data, "Sub-Award Primary Place of Performance": data},
        mock_usa_client,
    )
    for loc in (
        transaction.recipient_location,
        transaction.place_of_performance,
        subaward.recipient.location,
        subaward.place_of_performance,
    ):
        assert loc.district_original == "IA-01"
        assert loc.district_current is None
    assert mock_usa_client.get_request_count() == 0
