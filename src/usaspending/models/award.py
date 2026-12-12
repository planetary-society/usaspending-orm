"""Award model for USASpending data."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from functools import cached_property, partial
from threading import RLock
from typing import TYPE_CHECKING, Any, ClassVar

from ..exceptions import ValidationError
from ..utils.dates import to_date
from ..utils.numbers import to_decimal, to_int
from ..utils.textcase import TextFormatter, titlecase_name
from ..utils.validations import validate_agency_type
from .agency import Agency
from .award_identifier import _PLACEHOLDER, parse_award_identifier
from .award_types import DOWNLOAD_TYPES, is_valid_award_type
from .download import AwardType, FileFormat
from .lazy_record import _MISSING, LazyRecord
from .location import Location
from .period_of_performance import PeriodOfPerformance
from .recipient import Recipient
from .subtier_agency import SubTierAgency

if TYPE_CHECKING:
    from ..download.job import DownloadJob
    from ..queries.award_accounts_query import AwardAccountsQuery
    from ..queries.award_transactions_search import AwardTransactionsSearch
    from ..queries.funding_search import FundingSearch
    from ..queries.subawards_search import SubAwardsSearch
    from .base_model import _Fill, _ModelClient


class _AwardCachedProperty(cached_property):
    """Serialize projection construction with replacement by award detail."""

    def __get__(self, instance: Award | None, owner: type[Award] | None = None) -> Any:
        """Compute or return the cached value, locking while detail may still load.

        Args:
            instance: The award being read, or None for class access.
            owner: The class through which the attribute was accessed.

        Returns:
            Any: The cached value, or this descriptor for class access.
        """
        if instance is None or instance._details_fetched:
            return super().__get__(instance, owner)
        # cached_property writes to the instance after its getter returns.
        # Hold the lock through that write so a detail load can invalidate it.
        with instance._detail_lock:
            return super().__get__(instance, owner)


class Award(LazyRecord):
    """Rich wrapper around a USAspending award record.

    This class serves as the base for all award types (Contract, Grant, IDV, Loan)
    and provides access to common fields and related resources like recipients,
    agencies, transactions, and subawards.
    """

    # Download type for bulk download API - override in subclasses
    _download_type: str | None = None

    # A search row is a partial copy of this award's detail, so its nulls are
    # unknown until detail loads.
    _PARTIAL_NULLS_LOAD = True

    _OBLIGATION_FIELDS = ("total_obligation", "Award Amount")
    _AMOUNT_FIELDS = (*_OBLIGATION_FIELDS, "Loan Amount", "total_funding")

    # Base fields common to all award types
    SEARCH_FIELDS: ClassVar[list[str]] = [
        "Award ID",
        "recipient_id",
        "Recipient Name",
        "Recipient DUNS Number",
        "Recipient UEI",
        "Recipient Location",
        "Awarding Agency",
        "Awarding Agency Code",
        "Awarding Sub Agency",
        "Awarding Sub Agency Code",
        "Funding Agency",
        "Funding Agency Code",
        "Funding Sub Agency",
        "Funding Sub Agency Code",
        "Place of Performance City Code",
        "Place of Performance State Code",
        "Place of Performance Country Code",
        "Place of Performance Zip5",
        "Description",
        "Last Modified Date",
        "Base Obligation Date",
        "prime_award_recipient_id",
        "generated_internal_id",
        "def_codes",
        "COVID-19 Obligations",
        "COVID-19 Outlays",
        "Infrastructure Obligations",
        "Infrastructure Outlays",
        "Primary Place of Performance",
    ]

    def __init__(self, data_or_id: dict[str, Any] | str, client: _ModelClient):
        """Initialize Award instance.

        Args:
            data_or_id: Either a dictionary containing award data (must include 'generated_unique_award_id'),
                or a string representing the unique award identifier.
                If a dictionary is provided with additional properties, those will be used to populate the instance.
            client: USASpendingClient client instance.

        Raises:
            ValidationError: If data_or_id is not a dict or string, or if required keys are missing.
        """
        # Use the base validation method
        raw = self.validate_init_data(
            data_or_id,
            "Award",
            id_field="generated_unique_award_id",
            allow_string_id=True,
        )
        super().__init__(raw, client)
        self._detail_lock = RLock()
        self._original_locations: dict[str, Any] | None = None

    def __getstate__(self) -> dict[str, Any]:
        """Return copyable state without the per-instance detail lock.

        Returns:
            dict[str, Any]: The instance attributes, excluding the lock.
        """
        state = self.__dict__.copy()
        state.pop("_detail_lock", None)
        return state

    def __setstate__(self, state: dict[str, Any]) -> None:
        """Restore copied state with a fresh detail lock.

        Args:
            state: Attributes produced by :meth:`__getstate__`.
        """
        self.__dict__.update(state)
        self._detail_lock = RLock()

    def _ensure_details(self) -> None:
        """Share the first successful load between readers of this award."""
        if not self._details_fetched:
            with self._detail_lock:
                super()._ensure_details()

    def _fetch_details(self) -> dict[str, Any]:
        """Read the same validated raw response as a direct award lookup."""
        from ..queries.award_query import AwardQuery

        award_id = self.generated_unique_award_id
        if not award_id:
            raise ValidationError(
                "Cannot lazy-load Award data. Property `generated_unique_award_id` is required to fetch details."
            )
        return AwardQuery(self._client)._get_resource(award_id)

    def _apply_details(self, data: dict[str, Any]) -> None:
        """Preserve object identity and rebuild projections replaced by detail.

        Args:
            data: The award detail response.
        """
        from .award_factory import _award_class

        if type(self) is Award:
            self.__class__ = _award_class(data)
        super()._apply_details(data)
        # Every cached relationship is a view of the payload just replaced.
        for name in list(self.__dict__):
            if isinstance(getattr(type(self), name, None), cached_property):
                del self.__dict__[name]

    def _detail_fill(self, key: str) -> _Fill | None:
        """Return a loader for one nested section of this award's detail.

        A model built from search columns uses it to complete itself. Every
        loader shares this award's single detail load.

        Args:
            key: The detail section, such as ``"period_of_performance"``.

        Returns:
            Optional[_Fill]: The loader, or None when there is nothing to load:
            the section is already present, detail has already loaded, or the
            award has no generated ID.
        """
        if key in self._data or self._details_fetched or not self.generated_unique_award_id:
            return None

        def fill() -> dict[str, Any] | None:
            self._ensure_details()
            section = self._data.get(key)
            return section if isinstance(section, dict) else None

        return fill

    def _typed_identifier(self, field: str, *prefixes: str) -> str | None:
        """Recover a typed identifier from a recognized generated ID.

        Args:
            field: The payload key holding the identifier, such as ``"piid"``.
            *prefixes: Generated ID prefixes whose identifier segment is ``field``.

        Returns:
            Optional[str]: The identifier, or None.
        """
        if field not in self._data and (self.generated_unique_award_id or "").startswith(prefixes):
            return self.award_identifier or self._lazy_get(field)
        return self._lazy_get(field)

    # Core Award properties
    @property
    def id(self) -> int | None:
        """Internal USASpending database ID for this award.

        Returns:
            Optional[int]: Internal USASpending database ID.
        """
        return self._lazy_get("id", "internal_id")

    @property
    def generated_unique_award_id(self) -> str | None:
        """The award identifier used across USASpending and its Broker systems.

        The code is created by combining various identifiers of award type, awarding
        agency codes, and other standard identifiers.

        Returns:
            Optional[str]: The generated unique award identifier.
        """
        # This cannot be lazy-loaded since it's required to fetch details
        return self.get_value(["generated_unique_award_id", "generated_internal_id"])

    @property
    def award_generated_internal_id(self) -> str | None:
        """Alias for :attr:`generated_unique_award_id`.

        Matches the name used by :class:`~usaspending.models.SubAwardSummary`
        and the grouped subaward endpoint.

        Returns:
            Optional[str]: The generated unique award identifier.
        """
        return self.generated_unique_award_id

    @property
    def award_identifier(self) -> str:
        """General-purpose award identifier, type-agnostic.

        Specific property getters for PIID, FAIN, and URI are implemented in subclasses such as Contract, Grant, and IDV.
        Use this property for a unified identifier, and refer to subclass documentation for type-specific identifiers.

        Returns:
            str: The award identifier (PIID, FAIN, or URI), or empty string if not found.
        """
        return parse_award_identifier(self.generated_unique_award_id) or ""

    @property
    def category(self) -> str:
        """Plain English description of the award type.

        Returns:
            str: One of "contract", "grant", "idv", "loan", or "other" if unknown.
        """
        return self._lazy_get("category", default="")

    @property
    def type(self) -> str | None:
        """Award's subtype code.

        See `award_types.py` for all valid codes.

        Returns:
            Optional[str]: The award subtype code, or None when the award
            reports none.
        """
        return self._lazy_get("type")

    @property
    def award_type_code(self) -> str | None:
        """More expressive property name for `type` to avoid confusion with Python built-in.

        Returns:
            Optional[str]: The award subtype code.
        """
        return self.type

    @property
    def type_description(self) -> str | None:
        """Plain text description of the award type.

        Returns:
            Optional[str]: The description of the award type, or None when the
            award reports none.
        """
        return self._lazy_get("type_description", "Contract Award Type", "Award Type")

    @property
    def description(self) -> str:
        """Brief, plain English summary of the award.

        Returns:
            str: The award description in sentence case, or empty string if not available.
        """
        desc = self._lazy_get("description", "Description")
        if isinstance(desc, str):
            return TextFormatter.to_sentence_case(desc)
        return ""

    @property
    def total_obligation(self) -> Decimal | None:
        """The amount of money the government is obligated to pay for the award.

        This is a system generated element providing the sum of all the amounts
        entered in the "Action Obligation" field.

        Returns:
            Optional[Decimal]: The total obligated amount, or None when the
            award reports none. A reported zero returns ``Decimal("0.00")``.
        """
        return to_decimal(self._lazy_get(*self._OBLIGATION_FIELDS))

    @property
    def subaward_count(self) -> int:
        """Number of subawards associated with this award.

        Returns:
            int: The count of subawards.
        """
        return to_int(self._lazy_get("subaward_count", default=0)) or 0

    @property
    def total_subaward_amount(self) -> Decimal | None:
        """Total amount of subawards for this award.

        Returns:
            Optional[Decimal]: The total subaward amount, or None if not available.
        """
        return to_decimal(self._lazy_get("total_subaward_amount", default=None))

    @property
    def date_signed(self) -> date | None:
        """Date the award was signed by the Government or a binding agreement was reached.

        Returns:
            Optional[date]: The date the award was signed, or None if not available.
        """
        return to_date(self._lazy_get("date_signed", "Base Obligation Date", default=None))

    @property
    def base_obligation_date(self) -> date | None:
        """Base obligation date for the award (alias for date_signed).

        Returns:
            Optional[date]: The base obligation date, or None if not available.
        """
        return self.date_signed

    @property
    def total_account_outlay(self) -> Decimal | None:
        """Total amount of money paid out for the award from associated federal accounts.

        Returns:
            Optional[Decimal]: The total account outlay amount, or None if not available.
        """
        return to_decimal(self._lazy_get("total_account_outlay", default=None))

    @property
    def total_account_obligation(self) -> Decimal | None:
        """Total amount obligated for this award from associated federal accounts.

        Returns:
            Optional[Decimal]: The total account obligation amount, or None if not available.
        """
        return to_decimal(self._lazy_get("total_account_obligation", default=None))

    @property
    def total_outlay(self) -> Decimal | None:
        """Total outlay amount for the award.

        Returns:
            Optional[Decimal]: The total outlay amount, or None if not available.
        """
        return to_decimal(self._lazy_get("total_outlay", "Total Outlays", default=None))

    @property
    def account_outlays_by_defc(self) -> list[dict[str, Any]]:
        """Outlays broken down by Disaster Emergency Fund Code (DEFC).

        Returns:
            List[Dict[str, Any]]: List of outlay records by DEFC code.
        """
        return self._lazy_get("account_outlays_by_defc", default=[])

    @property
    def account_obligations_by_defc(self) -> list[dict[str, Any]]:
        """Obligations broken down by Disaster Emergency Fund Code (DEFC).

        Returns:
            List[Dict[str, Any]]: List of obligation records by DEFC code.
        """
        return self._lazy_get("account_obligations_by_defc", default=[])

    @_AwardCachedProperty
    def parent_award(self) -> Award | None:
        """Reference to parent award for child awards.

        Returns:
            Optional[Award]: The parent award object, or None if this is a parent award.
        """
        data = self._lazy_get("parent_award")
        from .award_factory import create_award

        return create_award(data, self._client_ref) if data else None

    @property
    def executive_details(self) -> dict[str, Any] | None:
        """Executive compensation details for the award recipient.

        Returns:
            Optional[Dict[str, Any]]: Executive compensation data, or None if not available.
        """
        return self._lazy_get("executive_details")

    @property
    def recipient_uei(self) -> str | None:
        """Recipient Unique Entity Identifier (UEI) reported on this award.

        Returns:
            Optional[str]: The recipient's UEI, or None if not available.
        """
        return self._lazy_get(
            ("recipient", "recipient_uei"), ("recipient", "uei"), "recipient_uei", "Recipient UEI"
        )

    @property
    def covid19_obligations(self) -> Decimal | None:
        """COVID-19 related obligations amount.

        Returns:
            Optional[Decimal]: The COVID-19 obligations amount, or None when the
            award reports none. A reported zero returns ``Decimal("0.00")``.
        """
        return to_decimal(self._lazy_get("covid19_obligations", "COVID-19 Obligations"))

    @property
    def covid19_outlays(self) -> Decimal | None:
        """COVID-19 related outlays amount.

        Returns:
            Optional[Decimal]: The COVID-19 outlays amount, or None when the
            award reports none. A reported zero returns ``Decimal("0.00")``.
        """
        return to_decimal(self._lazy_get("covid19_outlays", "COVID-19 Outlays"))

    @property
    def infrastructure_obligations(self) -> Decimal | None:
        """Infrastructure related obligations amount.

        Returns:
            Optional[Decimal]: The infrastructure obligations amount, or None
            when the award reports none. A reported zero returns
            ``Decimal("0.00")``.
        """
        return to_decimal(
            self._lazy_get("infrastructure_obligations", "Infrastructure Obligations")
        )

    @property
    def infrastructure_outlays(self) -> Decimal | None:
        """Infrastructure related outlays amount.

        Returns:
            Optional[Decimal]: The infrastructure outlays amount, or None when
            the award reports none. A reported zero returns ``Decimal("0.00")``.
        """
        return to_decimal(self._lazy_get("infrastructure_outlays", "Infrastructure Outlays"))

    # Helper properties. These often map to field names returned by
    # the spending_by_award/Award Search results, or provide general access methods
    # that are common across award types.

    @property
    def award_amount(self) -> Decimal | None:
        """General helper for total obligated or loaned amount.

        Returns:
            Optional[Decimal]: The total award amount, or None when the award
            reports none. A reported zero returns ``Decimal("0.00")``.
        """
        fields = self._AMOUNT_FIELDS
        value = self._lazy_get(*fields)
        # A load can turn an ID-only award into a Loan, whose amount is its
        # face value; read again with that subtype's fields.
        if self._AMOUNT_FIELDS is not fields:
            value = self._lazy_get(*self._AMOUNT_FIELDS)
        return to_decimal(value)

    @property
    def start_date(self) -> date | None:
        """Award start date from period of performance or obligation data.

        Delegates rather than reading the flat keys again. Doing both is what let
        the two disagree: this property ordered `Base Obligation Date` ahead of
        `Period of Performance Start Date` where the period model orders them the
        other way, and its end-date twin read a spelling nothing else in the
        package uses.

        Returns:
            Optional[date]: The award start date, or None if not available.
        """
        period = self.period_of_performance
        return period.start_date if period else None

    @property
    def end_date(self) -> date | None:
        """Award end date from period of performance data.

        Returns:
            Optional[date]: The award end date, or None if not available.
        """
        period = self.period_of_performance
        return period.end_date if period else None

    @property
    def usa_spending_url(self) -> str:
        """USASpending.gov public URL for this award.

        Returns:
            str: The public URL for this award, or empty string if award ID unavailable.
        """
        award_id = self.generated_unique_award_id
        if award_id and isinstance(award_id, str):
            return f"https://www.usaspending.gov/award/{award_id}/"
        else:
            return ""

    # Properties that return complex objects and related award data
    #
    # Currently implemented are:
    #
    # Belongs To (one-to-one relationships):
    # - parent_award (Award object: parent award if this is a child award)
    # - recipient (Recipient object: details about the award recipient)
    # - funding_agency (Agency object: details about the funding agency)
    # - awarding_agency (Agency object: details about the awarding agency)
    # - funding_subtier_agency (SubTierAgency object: details about the funding subtier agency)
    # - awarding_subtier_agency (SubTierAgency object: details about the awarding subtier agency)
    #
    # Has One (one-to-one relationships):
    # - period_of_performance (PlaceOfPerformance object: Start and End dates for award)
    # - place_of_performance (Location object: location where the work is performed)
    #
    # Has Many (one-to-many relationships):
    # - transactions (AwardTransactionsSearch object: query builder for transactions associated with the award)
    # - funding (FundingSearch object: query builder for treasury funding records (outlay and obligation) associated with the award)
    # - subawards (SubAwardsSearch object: query builder for subawards associated with the award)

    @_AwardCachedProperty
    def period_of_performance(self) -> PeriodOfPerformance | None:
        """Award period of performance dates.

        Returns:
            Optional[PeriodOfPerformance]: Period of performance object with start/end dates, or None.
        """
        if "period_of_performance" not in self.raw and any(
            key in self.raw for key in PeriodOfPerformance._SEARCH_KEYS
        ):
            return PeriodOfPerformance._from_search_result(
                self.raw, self._detail_fill("period_of_performance")
            )
        data = self._lazy_get("period_of_performance")
        return PeriodOfPerformance(data) if isinstance(data, dict) else None

    # Each location's award search column and its path in the award detail.
    _LOCATION_PATHS: ClassVar[dict[str, tuple[str, ...]]] = {
        "Recipient Location": ("recipient", "location"),
        "Primary Place of Performance": ("place_of_performance",),
    }

    def _find_original_locations(self) -> dict[str, Any]:
        """Retrieve search-only districts without merging search fields into detail.

        Returns:
            dict[str, Any]: The award's search locations keyed by search column,
            or an empty dict when the award cannot be searched for or the
            search holds no such award.

        Raises:
            APIError: If the search ends before a match or exhaustion.
        """
        from ..queries.awards_search import AwardsSearch

        generated_id = self.generated_unique_award_id
        if not generated_id:
            return {}
        # A partial award may not hold its type yet; an empty result is cached.
        type_code = self.type
        if not is_valid_award_type(type_code):
            return {}
        # Some display identifiers themselves contain underscores and cannot
        # be unambiguously parsed out of the generated ID.
        if generated_id.startswith("CONT_"):
            field = "piid"
        elif generated_id.startswith("ASST_AGG_"):
            field = "uri"
        else:
            field = "fain"
        identifier = self.award_identifier or self.raw.get(field)
        if not isinstance(identifier, str) or not identifier.strip() or identifier == _PLACEHOLDER:
            return {}
        return AwardsSearch(self._client)._find_original_locations(
            generated_id, identifier, type_code
        )

    def _district_location(self, search_key: str, current: bool) -> dict[str, Any] | None:
        """Resolve a district from its own endpoint, even after a relationship is rebuilt.

        Args:
            search_key: The search column naming the location, either
                ``"Recipient Location"`` or ``"Primary Place of Performance"``.
            current: True for the award detail's current district, False for
                the originally reported district from award search.

        Returns:
            Optional[dict[str, Any]]: The location payload from that source,
            or None when it reports no such location.
        """
        with self._detail_lock:
            if current:
                path = self._LOCATION_PATHS[search_key]
                if path[0] not in self.raw and self.generated_unique_award_id:
                    self._ensure_details()
                data = self._local_value((path,))
            elif search_key in self.raw:
                # Detail loading preserves these flat search keys, including nulls.
                data = self.raw[search_key]
            else:
                if self._original_locations is None:
                    self._original_locations = self._find_original_locations()
                data = self._original_locations.get(search_key)
            return data if isinstance(data, dict) else None

    def _recipient_location(self, search: bool) -> Location | None:
        """Keep the award's location independent of any later recipient profile load.

        Args:
            search: Whether the recipient was built from award search columns.

        Returns:
            Optional[Location]: The recipient location this award reports, or None.
        """
        key = "Recipient Location"
        resolve = partial(self._district_location, key)
        data = self.raw[key] if search and key in self.raw else resolve(True)
        return Location._from_report(data, resolve) if isinstance(data, dict) and data else None

    @_AwardCachedProperty
    def place_of_performance(self) -> Location | None:
        """Award place of performance location.

        Returns:
            Optional[Location]: Location object for where work is performed, or None.
        """
        data = self._lazy_get("place_of_performance", "Primary Place of Performance", default=None)
        if not isinstance(data, dict) or not data:
            return None

        # Check if all values in the dict are None/null (common for IDV awards)
        if all(v is None for v in data.values()):
            return None

        return Location._from_report(
            data,
            partial(self._district_location, "Primary Place of Performance"),
            self._detail_fill("place_of_performance"),
        )

    @_AwardCachedProperty
    def recipient(self) -> Recipient | None:
        """Award recipient with lazy loading.

        Returns:
            Optional[Recipient]: Recipient object with award recipient details, or None.
        """
        search = "recipient" not in self.raw and any(
            key in self.raw for key in Recipient._SEARCH_KEYS
        )
        if search:
            recipient = Recipient._from_search_result(self.raw, self._client_ref)
        else:
            data = self._lazy_get("recipient")
            if not isinstance(data, dict):
                return None
            recipient = Recipient(data, self._client_ref)
        recipient._award_location = partial(self._recipient_location, search)
        return recipient

    def _load_agency_data(self, agency_type: str) -> dict[str, Any] | None:
        """Load agency data from either nested or flat structure.

        Args:
            agency_type: Either "funding" or "awarding".

        Returns:
            Agency data from award detail, search columns, or an IDV child row.

        Raises:
            ValidationError: If agency_type is not "funding" or "awarding".
        """
        validate_agency_type(agency_type)

        prefix = agency_type.capitalize()
        nested_key = f"{agency_type}_agency"
        if nested_key in self.raw:
            nested = self.raw[nested_key]
            if isinstance(nested, dict):
                return nested
            if not isinstance(nested, str):
                return None

        name_key = f"{prefix} Agency"
        code_key = f"{prefix} Agency Code"
        sub_name_key = f"{prefix} Sub Agency"
        sub_code_key = f"{prefix} Sub Agency Code"
        if nested_key in self.raw or any(
            key in self.raw for key in (name_key, code_key, sub_name_key, sub_code_key)
        ):
            slug_keys = (f"{agency_type}_agency_slug",)
            if agency_type == "awarding":
                slug_keys += ("agency_slug",)
            subtier = {}
            if sub_name_key in self.raw or sub_code_key in self.raw:
                subtier = {"name": self.raw.get(sub_name_key), "code": self.raw.get(sub_code_key)}
            # Copy only the columns the row has, so the Agency loads the rest.
            data: dict[str, Any] = {"toptier_agency": {}, "subtier_agency": subtier}
            for field, keys in (
                ("name", (nested_key, name_key)),
                ("code", (code_key,)),
                ("slug", slug_keys),
            ):
                value = self._local_value(keys)
                if value is not _MISSING:
                    data["toptier_agency"][field] = value
            # Beside a search row's agency column, the ID is the toptier agency's.
            # An IDV child row's ID is its subtier's, and search reports
            # funding_agency_id as null on every row, so neither is copied.
            agency_id = self.raw.get(f"{agency_type}_agency_id")
            if name_key in self.raw and agency_id is not None:
                data["toptier_agency"]["agency_id"] = agency_id
            return data

        fetched = self._lazy_get(nested_key)
        return fetched if isinstance(fetched, dict) else None

    def _build_agency(self, agency_type: str) -> Agency | None:
        """Build the toptier Agency for one side of the award.

        Args:
            agency_type: Either "funding" or "awarding".

        Returns:
            Optional[Agency]: The agency, or None when the award reports none.
        """
        data = self._load_agency_data(agency_type)

        if not data:
            return None

        # Copy only fields the payload has, so an absent one still lazy-loads.
        # Agency flattens the toptier fields up beside the agency-level ones.
        # The detail's `id` is the subtier's, so it goes to the SubTierAgency.
        keys = ("has_agency_page", "office_agency_name", "toptier_agency")
        return Agency({k: data[k] for k in keys if k in data}, self._client_ref)

    def _build_subtier_agency(self, agency_type: str) -> SubTierAgency | None:
        """Build the SubTierAgency for one side of the award.

        Args:
            agency_type: Either "funding" or "awarding".

        Returns:
            Optional[SubTierAgency]: The subtier agency, or None when the award
            reports none.
        """
        data = self._load_agency_data(agency_type)

        if not data:
            return None

        subtier_data = data.get("subtier_agency")
        if not subtier_data:
            return None

        # The detail's `id` and office name live at the agency level, but
        # belong to the subtier.
        subtier_data = subtier_data.copy()
        if "id" in data:
            subtier_data["agency_id"] = data["id"]
        office_name = data.get("office_agency_name")
        if office_name:
            subtier_data["office_agency_name"] = office_name

        return SubTierAgency(subtier_data)

    @_AwardCachedProperty
    def funding_agency(self) -> Agency | None:
        """Funding agency information.

        Returns:
            Optional[Agency]: Agency object for the funding agency, or None.
        """
        return self._build_agency("funding")

    @_AwardCachedProperty
    def awarding_agency(self) -> Agency | None:
        """Awarding agency information.

        Returns:
            Optional[Agency]: Agency object for the awarding agency, or None.
        """
        return self._build_agency("awarding")

    @_AwardCachedProperty
    def funding_subtier_agency(self) -> SubTierAgency | None:
        """Funding subtier agency information.

        Returns:
            Optional[SubTierAgency]: SubTierAgency object for the funding subtier, or None.
        """
        return self._build_subtier_agency("funding")

    @_AwardCachedProperty
    def awarding_subtier_agency(self) -> SubTierAgency | None:
        """Awarding subtier agency information.

        Returns:
            Optional[SubTierAgency]: SubTierAgency object for the awarding subtier, or None.
        """
        return self._build_subtier_agency("awarding")

    @property
    def transactions(self) -> AwardTransactionsSearch:
        """Get transactions query builder for this award.

        Returns an AwardTransactionsSearch object that can be further filtered and chained.

        Examples:
            >>> award.transactions.count()  # Get count without loading all data
            >>> award.transactions.limit(10).all()  # Get first 10 transactions
            >>> award.transactions.all()  # Every transaction, as a list

        Returns:
            AwardTransactionsSearch: The query builder for transactions.
        """
        return self._client.transactions.award_id(self.generated_unique_award_id)

    @property
    def funding(self) -> FundingSearch:
        """Get funding query builder for this award.

        Returns a FundingSearch object that can be further filtered and chained.

        Examples:
            >>> award.funding.count()  # Get count without loading all data
            >>> award.funding.order_by(
            ...     "fiscal_date", "asc"
            ... ).all()  # Get all funding records sorted by date
            >>> award.funding.limit(10).all()  # The first 10 funding records, as a list

        Returns:
            FundingSearch: The query builder for funding.
        """
        return self._client.funding.award_id(self.generated_unique_award_id)

    @property
    def accounts(self) -> AwardAccountsQuery:
        """Get accounts query builder for this award.

        Returns an AwardAccountsQuery object for federal accounts
        associated with this award's funding.

        Examples:
            >>> award.accounts.count()  # Get count without loading all data
            >>> award.accounts.all()  # Every account, as a list
            >>> award.accounts.order_by("amount", "desc").all()  # Sort by amount

        Returns:
            AwardAccountsQuery: The query builder for accounts.
        """
        return self._client.award_accounts.award_id(self.generated_unique_award_id)

    @property
    def subawards(self) -> SubAwardsSearch:
        """Get subawards query builder for this award.

        Returns:
            SubAwardsSearch: Query builder object for subawards (implemented in subclasses).

        Raises:
            NotImplementedError: If not implemented in the subclass.
        """
        raise NotImplementedError()

    # Downloading detailed award data
    @property
    def download_type(self) -> AwardType:
        """Type required by the download API.

        Returns:
            AwardType: Download type ('contract', 'assistance', or 'idv').

        Raises:
            NotImplementedError: If download is not supported for this award type.
        """
        if self._download_type is None:
            raise NotImplementedError(
                f"Download not supported for {self.__class__.__name__}. "
                "Only Contract, Grant, and IDV awards support bulk downloads."
            )
        if self._download_type not in DOWNLOAD_TYPES:
            # Guards the name-based dispatch in download(): DownloadResource has
            # other public methods, so an unrecognized type must not reach it.
            raise NotImplementedError(
                f"{self.__class__.__name__} declares unknown download type "
                f"{self._download_type!r}. Expected one of {sorted(DOWNLOAD_TYPES)}."
            )
        return self._download_type

    def download(
        self, file_format: FileFormat = "csv", destination_dir: str | None = None
    ) -> DownloadJob:
        """Queue a download job for this award's detailed data.

        This utilizes the USASpending bulk download API, which queues the request
        and processes it asynchronously.

        Args:
            file_format: The format of the file(s) in the zip file containing the data.
            destination_dir: Directory where the file will be saved (defaults to CWD).

        Returns:
            DownloadJob: A DownloadJob object. Use job.wait_for_completion() to block until finished.

        Raises:
            ConfigurationError: If the Award instance lacks a client reference.
            ValidationError: If the award ID or download type is missing/invalid.

        Example:
            >>> contract = client.awards.find_by_generated_id("CONT_AWD_123...")
            >>> job = contract.download(destination_dir="./data")
            >>> print(f"Job queued: {job.file_name}. Waiting...")
            >>> extracted_files = job.wait_for_completion(timeout=600)
            >>> print(f"Download complete. Files: {extracted_files}")
        """

        award_id = self.generated_unique_award_id

        if not award_id:
            # If we don't have an award ID, we cannot proceed
            raise ValidationError(
                "Cannot download award data without a 'generated_unique_award_id'. Ensure the award object is fully loaded."
            )

        # Each download type names the DownloadResource method that queues it, so
        # no dispatch table is needed. download_type validates against
        # DOWNLOAD_TYPES first, so the attribute is guaranteed to exist.
        download_type = self.download_type
        queue_download = getattr(self._client.downloads, download_type)

        return queue_download(award_id, file_format, destination_dir)

    def __repr__(self) -> str:
        """String representation of Award.

        Returns:
            str: Formatted string showing award ID and recipient name.
        """
        name = self._local_value(
            (("recipient", "recipient_name"), ("recipient", "name"), "Recipient Name")
        )
        recipient_name = titlecase_name(name) if isinstance(name, str) and name else "?"
        award_id = self.award_identifier or self.generated_unique_award_id or "?"
        return f"<Award {award_id} -> {recipient_name}>"
