"""Agency model for USASpending data."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from functools import cached_property
from typing import TYPE_CHECKING, Any

from ..logging_config import USASpendingLogger
from ..utils.dates import to_date
from ..utils.numbers import to_decimal, to_int
from .award_types import (
    CONTRACT_CODES,
    DIRECT_PAYMENT_CODES,
    GRANT_CODES,
    IDV_CODES,
    LOAN_CODES,
    OTHER_CODES,
)
from .def_code import DefCode
from .lazy_record import LazyRecord

if TYPE_CHECKING:
    from ..queries.awards_search import AwardsSearch
    from ..queries.federal_accounts_query import FederalAccountsQuery
    from .base_model import _ModelClient
    from .federal_account import FederalAccount
    from .subtier_agency import SubTierAgency

logger = USASpendingLogger.get_logger(__name__)


class Agency(LazyRecord):
    """Rich wrapper around a USAspending toptier agency record.

    This model represents a toptier agency with its essential properties.
    For subtier agency information, use the SubTierAgency model separately.
    """

    @classmethod
    def _from_row(cls, row: dict[str, Any], side: str, client: _ModelClient) -> Agency:
        """Build the toptier agency a funding or account row names for one side.

        Copies only the columns the row has, so a column it lacks still lazy-loads.
        The row's ``{side}_agency_id`` is the subtier's ID, so it is not copied
        and the Agency loads its own.

        Args:
            row: A funding or award account row.
            side: The column prefix, ``"funding"`` or ``"awarding"``.
            client: The client the new model should hold.

        Returns:
            Agency: The agency the row names.
        """
        columns = {
            "toptier_agency_id": f"{side}_toptier_agency_id",
            "name": f"{side}_agency_name",
            "abbreviation": f"{side}_agency_abbreviation",
            "slug": f"{side}_agency_slug",
        }
        return cls({field: row[col] for field, col in columns.items() if col in row}, client)

    def __init__(self, data: dict[str, Any], client: _ModelClient):
        """Initialize Agency instance.

        Args:
            data: Toptier agency data merged with top-level agency fields.
                Can be flat structure or nested with toptier_agency dict.
            client: USASpendingClient client instance.
        """
        # Use the base validation method (dict-only)
        raw = self.validate_init_data(data, "Agency", allow_string_id=False)

        # Normalize nested toptier_agency structure to flat format
        # This handles data from various API responses that may nest agency info
        if "toptier_agency" in raw and isinstance(raw.get("toptier_agency"), dict):
            toptier_data = raw.pop("toptier_agency")
            # Merge toptier fields (toptier_code, name, abbreviation, etc.)
            # without overwriting existing top-level keys
            for key, value in toptier_data.items():
                if key not in raw or raw[key] is None:
                    raw[key] = value

        super().__init__(raw, client)

    def _fetch_details(self) -> dict[str, Any] | None:
        """Fetch full agency details if we have a toptier_code and client.

        Returns:
            Optional[Dict[str, Any]]: Full agency data from the API, or None if
            the API has no such agency or rejected the code.

        Raises:
            USASpendingError: If the failure is not an answer about this agency,
                such as a server error, a rate limit, or a closed client session.
            requests.RequestException: If the request never reached the API.
        """
        toptier_code = self.toptier_code
        if not toptier_code:
            return None

        try:
            # Fetch full agency details using the toptier_code
            from ..queries.agency_query import AgencyQuery

            query = AgencyQuery(self._client)

            # Get fiscal_year if available in current data
            fiscal_year = self._data.get("fiscal_year")
            full_agency = query._get_resource_with_params(toptier_code, fiscal_year)

            return full_agency
        except Exception as e:
            if not self._is_absent_record(e):
                raise
            logger.debug(f"Could not fetch agency details for {toptier_code}: {e}")
            return None

    def _get_award_summary(
        self,
        award_type_codes: list[str] | None = None,
        fiscal_year: int | None = None,
        agency_type: str = "awarding",
    ) -> dict[str, Any] | None:
        """Fetch award summary data for a given agency code.

        Args:
            award_type_codes: Optional list of award type codes to filter by.
                If None, includes all award types.
            fiscal_year: Fiscal year to filter by. If None, defaults to the
                current fiscal year.
            agency_type: Type of agency relationship to filter by. Must be
                "awarding" or "funding". Defaults to "awarding".

        Returns:
            Optional[Dict[str, Any]]: Award summary data dictionary containing
            obligations, transaction counts, and other summary metrics, None
            if the agency has no code, or an empty dict if the API reports no
            such agency.

        Raises:
            USASpendingError: If the failure is not an answer about this agency,
                such as a server error, a rate limit, or a closed client session.
            requests.RequestException: If the request never reached the API.
        """
        # Get toptier code
        toptier_code = self.code
        if not toptier_code:
            logger.debug("Cannot fetch agency award summaries without agency code.")
            return None

        try:
            from ..queries.agency_award_summary import AgencyAwardSummary

            query = AgencyAwardSummary(self._client)

            return query.get_awards_summary(
                toptier_code=toptier_code,
                fiscal_year=fiscal_year,
                agency_type=agency_type,
                award_type_codes=award_type_codes,
            )
        except Exception as e:
            if not self._is_absent_record(e):
                raise
            logger.debug(f"Could not fetch award summary for {toptier_code}: {e}")
            return {}

    # Properties from full agency API endpoint

    @property
    def fiscal_year(self) -> int | None:
        """Fiscal year for the agency data.

        Returns:
            Optional[int]: The fiscal year for this agency's data, or None.
        """
        fiscal_year = self._lazy_get("fiscal_year")
        return to_int(fiscal_year)

    @property
    def toptier_code(self) -> str | None:
        """Agency toptier code (3-4 digit string).

        This is the Treasury Account Fund Symbol (TAFS) used to identify
        the agency at the top-tier level in the government hierarchy.

        Returns:
            Optional[str]: The toptier agency code, or None.
        """
        code = self.get_value(("toptier_code", "code"))
        return self._crosswalk_code if code is None else code

    @cached_property
    def _crosswalk_code(self) -> str | None:
        """Resolve the toptier code from the database ID once, remembering a miss too."""
        agency_id = self.get_value("toptier_agency_id")
        if agency_id is None:
            return None
        return self._client.agencies._toptier_code_for_id(agency_id)

    @property
    def code(self) -> str | None:
        """Alias for toptier_code property.

        Returns:
            Optional[str]: The toptier agency code, or None.
        """
        return self.toptier_code

    @property
    def name(self) -> str | None:
        """Primary agency name.

        Returns:
            Optional[str]: The official name of the agency, or None.
        """
        # Agency now contains toptier data directly
        return self._lazy_get("name")

    @property
    def abbreviation(self) -> str | None:
        """Primary agency abbreviation.

        Returns:
            Optional[str]: The official abbreviation of the agency, or None.
        """
        # Agency now contains toptier data directly
        return self._lazy_get("abbreviation")

    @property
    def id(self) -> int | None:
        """Alias for agency_id property.

        Returns:
            Optional[int]: The toptier agency's internal ID, or None.
        """
        return self.agency_id

    @property
    def agency_id(self) -> int | None:
        """USAspending's internal ID for this toptier agency.

        The value ``GET /api/v2/agency/{toptier_code}/`` reports as
        ``agency_id``, whichever response built this Agency. Award search rows
        report it as ``awarding_agency_id``. An award detail's
        ``awarding_agency.id``, and the ``*_agency_id`` of funding, account and
        IDV child rows, identify the award's subtier agency instead; read those
        from ``award.awarding_subtier_agency.agency_id`` or the row itself. An
        Agency built from those responses loads this value from its own record.

        Returns:
            Optional[int]: The toptier agency's internal ID, or None.
        """
        agency_id = self._lazy_get("agency_id", "id")
        return to_int(agency_id)

    @property
    def icon_filename(self) -> str | None:
        """Filename of the agency's icon/logo.

        Returns:
            Optional[str]: The filename of the agency's icon or logo image, or None.
        """
        return self._lazy_get("icon_filename")

    @property
    def mission(self) -> str | None:
        """Agency mission statement.

        Returns:
            Optional[str]: The official mission statement of the agency, or None.
        """
        return self._lazy_get("mission")

    @property
    def website(self) -> str | None:
        """Agency website URL.

        Returns:
            Optional[str]: The official website URL of the agency, or None.
        """
        return self._lazy_get("website")

    @property
    def congressional_justification_url(self) -> str | None:
        """URL to the agency's congressional justification.

        Returns:
            Optional[str]: The URL to the agency's congressional justification document, or None.
        """
        return self._lazy_get("congressional_justification_url")

    @property
    def about_agency_data(self) -> str | None:
        """Additional information about the agency's data.

        Returns:
            Optional[str]: Descriptive text about the agency's data quality,
            coverage, or other relevant information, or None.
        """
        return self._lazy_get("about_agency_data")

    @property
    def subtier_agency_count(self) -> int | None:
        """Number of subtier agencies under this agency.

        Returns:
            Optional[int]: The total count of subtier agencies that report
            to this toptier agency, or None.
        """
        count = self._lazy_get("subtier_agency_count")
        return to_int(count)

    @property
    def messages(self) -> list[str]:
        """API messages related to this agency data.

        Returns:
            List[str]: List of informational messages from the API
            related to this agency's data. Empty list if no messages.
        """
        messages = self._lazy_get("messages", default=[])
        if not isinstance(messages, list):
            return []
        return messages

    @property
    def def_codes(self) -> list[DefCode]:
        """List of Disaster Emergency Fund Codes (DEFC) for this agency.

        Returns:
            List[DefCode]: List of DefCode dataclass instances containing
            disaster emergency fund codes associated with this agency.
            Empty list if no DEFCs are available.
        """
        def_codes_data = self._lazy_get("def_codes", default=[])
        if not isinstance(def_codes_data, list):
            return []

        result = []
        for code_data in def_codes_data:
            if isinstance(code_data, dict):
                result.append(DefCode._from_api_data(code_data))

        return result

    # Properties derived or related to the agency record
    # These properties are not included in the agency detail API endpoint
    # (generally, they come from a related agency properties in an award)
    # so they cannot be lazy-loaded.

    @property
    def has_agency_page(self) -> bool | None:
        """Whether this agency has a dedicated page on USASpending.gov.

        Returns:
            Optional[bool]: The reported flag; otherwise True when a page slug is
            supplied, or None when page availability is unknown.
        """
        flag = self.get_value("has_agency_page")
        if flag is not None:
            return bool(flag)
        return True if self.slug else None

    @property
    def office_agency_name(self) -> str | None:
        """Name of the specific office within the agency.

        Returns:
            Optional[str]: The name of a specific office or division within
            the agency, or None.
        """
        return self.get_value("office_agency_name")

    @property
    def slug(self) -> str | None:
        """URL slug for this agency.

        Returns:
            Optional[str]: The URL-friendly slug identifier used in
            USASpending.gov URLs for this agency, or None.
        """
        return self.get_value("slug")

    @property
    def obligations(self) -> Decimal | None:
        """Alias for total_obligations property.

        Returns:
            Optional[Decimal]: The current fiscal year's total obligations
            for this agency, or None.
        """
        return self.total_obligations

    # Related and derived resources.
    # Some of these properties are provided by search query
    # results, others are helper methods that provide quick access
    # to related award and transaction data.

    @cached_property
    def total_obligations(self) -> Decimal | None:
        """Current fiscal year's total obligations made by this agency.

        Returns:
            Optional[Decimal]: The total dollar amount of obligations
            for the current fiscal year, or None.
        """
        obligations = self.get_value(["total_obligations", "obligations"])
        if obligations is None:
            # If not present, fetch from award summary
            return self.get_obligations()
        return to_decimal(obligations)

    @cached_property
    def latest_action_date(self) -> date | None:
        """Date of the most recent action for this agency's awards.

        Returns:
            Optional[date]: The date of the most recent award action
            associated with this agency, or None.
        """

        # Check if value is present already (often provided in search results)
        latest_action_date_string = self.get_value("latest_action_date")

        # If not, fetch from agency award summary endpoint
        if not latest_action_date_string:
            summary = self._get_award_summary()
            if summary:
                latest_action_date_string = summary.get("latest_action_date")

        return to_date(latest_action_date_string)

    @cached_property
    def transaction_count(self) -> int | None:
        """Total transaction count for this agency across all awards.

        Returns:
            Optional[int]: The total number of transactions associated
            with all awards for this agency, or None.
        """

        # Check if value is present already (often provided in search results)
        transaction_count = self.get_value("transaction_count")

        # If not, fetch from agency award summary endpoint
        if not transaction_count:
            transaction_count = self.get_transaction_count()

        return to_int(transaction_count)

    @property
    def awards(self) -> AwardsSearch:
        """Get an AwardsSearch instance pre-filtered to this agency as awarding agency.

        Returns:
            AwardsSearch: A query builder instance pre-filtered to show awards
            where this agency is the top-tier awarding agency. Use this to
            search and filter awards associated with this agency.
        """
        return self._client.awards.search().agency(self.name, "awarding", "toptier")

    @property
    def subagencies(self) -> list[SubTierAgency]:
        """Get list of subtier agencies under this toptier agency.

        Returns:
            List[SubTierAgency]: List of SubTierAgency model instances
            representing all subtier agencies that report to this
            toptier agency. Returns empty list if no subagencies
            are found or if there's an API error.
        """
        # Get toptier code
        toptier_code = self.code
        if not toptier_code:
            logger.debug("Cannot fetch sub-agencies without agency code.")
            return []

        try:
            from ..queries.sub_agency_query import SubAgencyQuery

            query = SubAgencyQuery(self._client, toptier_code)

            # Use fiscal year from this agency if available
            if self.fiscal_year:
                query = query.fiscal_year(self.fiscal_year)

            # Execute and return results
            return query.all()

        except Exception as e:
            logger.debug(f"Could not fetch sub-agencies for {toptier_code}: {e}")
            return []

    @property
    def federal_accounts(self) -> FederalAccountsQuery:
        """Get federal accounts with TAS codes for this agency.

        Returns a query-like object that supports iteration, filtering,
        ordering, and .count().

        The level is fetched once per Agency, so the reads below cost one request
        between them rather than one each. The corollary is that a long-lived
        Agency keeps reporting the accounts it first saw; construct a fresh one to
        pick up changes.

        Returns:
            FederalAccountsQuery: Lazy query for federal accounts.

        Example:
            >>> agency = client.agencies.find_by_toptier_code("080")
            >>> for account in agency.federal_accounts:
            ...     print(f"{account.code}: {account.title}")
            >>>
            >>> # Get count
            >>> print(len(agency.federal_accounts))
            >>> print(agency.federal_accounts.count())
            >>>
            >>> # Filter by account code or description
            >>> nasa_science = agency.federal_accounts.code("080-0120").first()
            >>> working_capital = agency.federal_accounts.description("Working Capital").first()
            >>>
            >>> # Access TAS codes from a federal account
            >>> account = agency.federal_accounts[0]
            >>> for tas in account.tas_codes:
            ...     print(tas.id)
        """
        # A seeded query never requests its own scope, so the ID crosswalk waits for iteration.
        known_code = self.get_value(("toptier_code", "code"))
        return self._new_federal_accounts_query(known_code)._seed(
            lambda: self._federal_accounts_level
        )

    def _new_federal_accounts_query(self, toptier_code: str | None) -> FederalAccountsQuery:
        """Build an unfetched query for this agency's federal accounts.

        Args:
            toptier_code: Agency code to scope the query to. If missing, the
                unscoped query yields no rows.

        Returns:
            FederalAccountsQuery: Unfetched query for this agency's accounts.
        """
        from ..queries.federal_accounts_query import FederalAccountsQuery

        return FederalAccountsQuery(self._client, toptier_code or "")

    @cached_property
    def _federal_accounts_level(self) -> list[FederalAccount]:
        """Fetch this agency's accounts once, as models rather than as a query.

        See "Who caches what" in :mod:`usaspending.queries.filter_tree_query` for
        why a model caches the models where a resource may cache the query.
        """
        return self._new_federal_accounts_query(self.code).all()

    def get_obligations(
        self,
        fiscal_year: int | None = None,
        agency_type: str = "awarding",
        award_type_codes: list[str] | None = None,
    ) -> Decimal | None:
        """Get obligations for this agency, optionally filtered.

        Args:
            fiscal_year: Fiscal year to filter by. If None, defaults to the
                current fiscal year.
            agency_type: Type of agency relationship to filter by. Must be
                "awarding" or "funding". Defaults to "awarding".
            award_type_codes: Optional list of award type codes to filter by.
                If None, includes all award types.

        Returns:
            Optional[Decimal]: Total obligations amount as a Decimal,
            or None if the agency has no code or the API reports no data.

        Raises:
            USASpendingError: If the failure is not an answer about this agency,
                such as a server error, a rate limit, or a closed client session.
            requests.RequestException: If the request never reached the API.
        """

        # Fetch from award summary API
        summary = self._get_award_summary(
            award_type_codes=award_type_codes,
            fiscal_year=fiscal_year,
            agency_type=agency_type,
        )
        return to_decimal(summary.get("obligations")) if summary else None

    @cached_property
    def contract_obligations(self) -> Decimal | None:
        """Contract obligations for this agency in the current fiscal year.

        Returns:
            Optional[Decimal]: The total dollar amount of contract obligations
            for this agency, or None if unavailable.
        """
        return self.get_obligations(award_type_codes=list(CONTRACT_CODES))

    @cached_property
    def grant_obligations(self) -> Decimal | None:
        """Grant obligations for this agency in the current fiscal year.

        Returns:
            Optional[Decimal]: The total dollar amount of grant obligations
            for this agency, or None if unavailable.
        """
        return self.get_obligations(award_type_codes=list(GRANT_CODES))

    @cached_property
    def idv_obligations(self) -> Decimal | None:
        """Indefinite Delivery Vehicle (IDV) obligations for this agency.

        Returns:
            Optional[Decimal]: The total dollar amount of IDV obligations
            for this agency in the current fiscal year, or None if unavailable.
        """
        return self.get_obligations(award_type_codes=list(IDV_CODES))

    @cached_property
    def loan_obligations(self) -> Decimal | None:
        """Loan obligations for this agency in the current fiscal year.

        Returns:
            Optional[Decimal]: The total dollar amount of loan obligations
            for this agency, or None if unavailable.
        """
        return self.get_obligations(award_type_codes=list(LOAN_CODES))

    @cached_property
    def direct_payment_obligations(self) -> Decimal | None:
        """Direct payment obligations for this agency in the current fiscal year.

        Returns:
            Optional[Decimal]: The total dollar amount of direct payment obligations
            for this agency, or None if unavailable.
        """
        return self.get_obligations(award_type_codes=list(DIRECT_PAYMENT_CODES))

    @cached_property
    def other_obligations(self) -> Decimal | None:
        """Other assistance obligations for this agency in the current fiscal year.

        Returns:
            Optional[Decimal]: The total dollar amount of other assistance obligations
            for this agency, or None if unavailable.
        """
        return self.get_obligations(award_type_codes=list(OTHER_CODES))

    def get_transaction_count(
        self,
        fiscal_year: int | None = None,
        agency_type: str = "awarding",
        award_type_codes: list[str] | None = None,
    ) -> int | None:
        """Get transaction count for this agency, optionally filtered.

        Args:
            fiscal_year: Fiscal year to filter by. If None, uses the agency's
                fiscal year or current fiscal year.
            agency_type: Type of agency relationship to filter by. Must be
                "awarding" or "funding". Defaults to "awarding".
            award_type_codes: Optional list of award type codes to filter by.
                If None, includes all award types.

        Returns:
            Optional[int]: Total transaction count as an integer,
            or None if the agency has no code or the API reports no data.

        Raises:
            USASpendingError: If the failure is not an answer about this agency,
                such as a server error, a rate limit, or a closed client session.
            requests.RequestException: If the request never reached the API.
        """
        # If no filters and we have existing data, return it
        if not any([fiscal_year, award_type_codes]) and agency_type == "awarding":
            existing = self._lazy_get("transaction_count")
            if existing is not None:
                return to_int(existing)

        # Fetch from award summary API
        summary = self._get_award_summary(
            award_type_codes=award_type_codes,
            fiscal_year=fiscal_year,
            agency_type=agency_type,
        )
        return to_int(summary.get("transaction_count")) if summary else None

    def __repr__(self) -> str:
        """String representation of Agency.

        Returns:
            str: A string representation showing the agency code and name
            in the format "<Agency CODE: NAME>".
        """
        # Local reads only: `name` can load the record, `code` the crosswalk.
        name = self.get_value("name") or "?"
        code = self.get_value(("toptier_code", "code")) or "?"
        return f"<Agency {code}: {name}>"
