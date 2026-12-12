"""
AwardsSearch Query Builder for USAspending.gov API.

This module provides a fluent interface for querying award data from the USAspending.gov API.
It wraps the following API endpoints:

1. **Primary Search Endpoint**: `/api/v2/search/spending_by_award/`
   - Returns detailed award information based on complex filter criteria
   - Supports pagination, sorting, and field selection
   - Full documentation: https://github.com/fedspendingtransparency/usaspending-api/blob/102960f58c87e0a7b6490dc0317055cbfcaa9b7b/usaspending_api/api_contracts/contracts/v2/search/spending_by_award.md

2. **Count Endpoint**: `/api/v2/search/spending_by_award_count/`
   - Returns counts of awards grouped by type
   - Used internally by the count() method
   - Full documentation: https://github.com/fedspendingtransparency/usaspending-api/blob/102960f58c87e0a7b6490dc0317055cbfcaa9b7b/usaspending_api/api_contracts/contracts/v2/search/spending_by_award_count.md

## Overview

The AwardsSearch class provides a chainable query builder pattern for constructing complex
award searches using the USAspending API. All filter methods return a new instance,
allowing for immutable query construction.

## Award Types

USAspending.gov categorizes awards into several types, each with specific codes:

Due to limitations in the API, you cannot mix different award type categories. Any query
must include one of the following award types:

- **Contracts**: Types A, B, C, D - Procurement contracts
- **IDVs**: Types IDV_A through IDV_E - Indefinite Delivery Vehicles
- **Grants**: Types 02, 03, 04, 05, F001, F002 - Grant awards
- **Loans**: Types 07, 08, F003, F004 - Loan awards
- **Direct Payments**: Types 06, 10, F006, F007 - Direct payment awards
- **Other**: Types 09, 11, -1, F005, F008, F009, F010 - Other assistance awards

Agencies began moving assistance reporting from the two-digit codes to the
F-codes in FY2026. The convenience methods such as ``.grants()`` include both
series; a hand-written list of only the two-digit codes undercounts from FY2026.

## Basic Usage Examples

### Example 1: Search for Recent Contracts

```python
from usaspending import USASpendingClient

client = USASpendingClient()

# Find contracts from FY2024 for small businesses
contracts = (
    client.awards.search()
    .contracts()  # Filter to contract types only
    .fiscal_year(2024)
    .recipient_type_names("small_business")
    .order_by("Last Modified Date", "desc")
    .limit(100)
)

for contract in contracts:
    print(
        f"{contract.recipient.name}: ${contract.award_amount or 0:,.2f} ${contract.period_of_performance.last_modified_date}"
    )
```

### Example 2: Search Grants by Agency

```python
# Find all grants from the Department of Education in 2023
grants = (
    client.awards.search()
    .grants()  # Filter to grant types
    .agency("Department of Education")
    .fiscal_year(2023)
)

print(f"Total grants: {grants.count()}")

# Iterate through results (automatically handles pagination)
for grant in grants:
    print(f"{grant.award_id}: {grant.description}")
```

### Example 3: Complex Multi-Filter Search

```python
# Search for NASA-related contracts in California since 2020
from datetime import date

results = (
    client.awards.search()
    .contracts()
    .agency("National Aeronautics and Space Administration")
    .time_period("2020-03-01", date.today().isoformat())
    .place_of_performance_locations({"state_code": "CA", "country_code": "USA"})
    .award_amounts({"lower_bound": 100000, "upper_bound": 10000000})
    .order_by("Last Modified Date", "desc")
)

for award in results.limit(50):
    print(f"{award.award_id}: {award.recipient.name}")
```


## Important Notes

The same filtering limitations and requirements that apply to the USAspending.gov API also apply here:

1. **Required Award Type Filter**: Every query must include a filter for `award_type_codes`.
    Use the `.award_type_codes()` method or convenience methods like `.contracts()`, `.grants()`, `.loans()`, `.idvs()`, `.direct_payments()`, or `.other_assistance()`
    to set the award type category.

2. **Single Category Restriction**: You cannot mix different award type categories
   (e.g., contracts and grants) in a single query. Use separate queries for each.

3. **Automatic Pagination**: Iterating over results automatically handles pagination.
   Use `limit()` to control returned result size.

"""

from __future__ import annotations

from typing import Any, ClassVar

from ..config import config
from ..exceptions import APIError, ValidationError
from ..logging_config import USASpendingLogger, log_query_execution
from ..models import Award
from ..models.award_factory import create_award, model_for_name

# Import award type codes from models
# These are defined by USASpending.gov and represent different categories of awards
from ..models.award_types import (
    categories_for_codes,
    category_for_exclusive_codes,
    validate_award_type_codes,
)
from ..utils.validations import validate_sort_field
from .filters import (
    SimpleListFilter,
)
from .query_builder import SearchQueryBuilder

logger = USASpendingLogger.get_logger(__name__)


class AwardsSearch(SearchQueryBuilder["Award"]):
    """
    Builds and executes spending_by_award search queries with complex filtering.

    This class provides a fluent interface for constructing queries against the
    USAspending.gov API's spending_by_award endpoint. All methods return new
    instances, ensuring immutability.

    Attributes:
        _client: The USASpending client instance for API communication.
        _filter_objects: List of filter objects to apply to the query.
        _order_by: Field to sort results by.
        _order_direction: Sort direction ('asc' or 'desc').

    See module docstring for detailed usage examples.
    """

    #: Extra keys selecting the spending level, sent with both search and count
    #: requests. Prime awards need none; SubAwardsSearch sets the subaward level.
    _SPENDING_LEVEL_PAYLOAD: ClassVar[dict[str, Any]] = {}

    @property
    def _endpoint(self) -> str:
        """
        Return the API endpoint for award searches.

        Returns:
            str: The endpoint path '/search/spending_by_award/'.
        """
        return "/search/spending_by_award/"

    def _find_original_locations(
        self, generated_id: str, identifier: str, type_code: str
    ) -> dict[str, Any]:
        """Find both search locations for a detail-only award.

        Display IDs can repeat across agencies and parent awards. The ordinary
        query iterator stops silently at the configured limit, which would
        turn an incomplete search into a cached negative result here.

        Args:
            generated_id: The award's generated unique ID, matched exactly.
            identifier: The award's display ID (PIID, FAIN or URI) to search by.
            type_code: The award's type code, which the search requires.

        Returns:
            dict[str, Any]: The matching row's ``Recipient Location`` and
            ``Primary Place of Performance``, or an empty dict when an
            exhausted search holds no such award.

        Raises:
            APIError: If a page is malformed, its cursor cannot continue the
                search, or ``default_result_limit`` ends the search first.
        """
        query = self.award_type_codes(type_code).award_ids(identifier)
        remaining = config.default_result_limit
        keys = tuple(Award._LOCATION_PATHS)
        payload = query._build_payload(page=1)
        payload["fields"] = ["Award ID", *keys]
        cursors: set[int | str] = set()
        while True:
            if remaining is not None:
                payload["limit"] = min(payload["limit"], remaining)
            response = self._client._make_request("POST", self._endpoint, json=payload)
            rows = response.get("results")
            metadata = response.get("page_metadata")
            if (
                not isinstance(rows, list)
                or not isinstance(metadata, dict)
                or not isinstance(metadata.get("hasNext"), bool)
            ):
                raise APIError("Invalid award search page while resolving original districts")
            for row in rows[:remaining]:
                if not isinstance(row, dict) or not row.get("generated_internal_id"):
                    raise APIError("Missing generated award ID in original district search")
                if row["generated_internal_id"] == generated_id:
                    return {key: row.get(key) for key in keys}
            if remaining is not None:
                remaining -= len(rows)
                if remaining < 0 or (remaining == 0 and metadata["hasNext"]):
                    raise APIError("Original district search exceeded default_result_limit")
            if not metadata["hasNext"]:
                return {}
            cursor = metadata.get("last_record_unique_id")
            sort_value = metadata.get("last_record_sort_value")
            # The same endpoint reports this ID as a string for subaward rows.
            if (
                not rows
                or not isinstance(cursor, (int, str))
                or cursor in cursors
                or sort_value is None
            ):
                raise APIError("Invalid pagination cursor in original district search")
            cursors.add(cursor)
            payload = {
                **payload,
                "page": payload["page"] + 1,
                "last_record_unique_id": cursor,
                "last_record_sort_value": sort_value,
            }

    def _build_payload(self, page: int) -> dict[str, Any]:
        """
        Construct the API request payload from filter objects.

        Args:
            page: The page number to retrieve (1-indexed).

        Returns:
            dict[str, Any]: The complete payload for the API request.

        Raises:
            ValidationError: If required 'award_type_codes' filter is missing.
        """

        final_filters = self._require_award_type_filters()

        payload = {
            "filters": final_filters,
            "fields": self._get_fields(),
            "limit": self._get_effective_page_size(),
            "page": page,
            **self._SPENDING_LEVEL_PAYLOAD,
        }

        # Add sorting parameters if specified
        if self._order_by:
            payload["sort"] = self._order_by
            payload["order"] = self._order_direction

        return payload

    def _transform_result(self, result: dict[str, Any]) -> Award:
        """
        Transform a single API result into an Award model instance.

        This method determines the appropriate Award subclass based on the
        award type codes in the current filters.

        Args:
            result: A single result dictionary from the API response.

        Returns:
            Award: An appropriate Award subclass instance (Contract, Grant, etc.).
        """
        # If we're filtering for a single award type category, add it to the result
        # This ensures the correct Award subclass is created even when the API
        # response doesn't include explicit type information
        category = category_for_exclusive_codes(self._get_award_type_codes())
        if category:
            result["category"] = category.singular

        return create_award(result, self._client)

    def _get_award_type_codes(self) -> set[str]:
        """
        Extract award type codes from current filters.

        Reads the first award-type filter object only, which is exact here
        because this builder's single-category rule keeps every code in one
        filter. Mixed-category builders must read the aggregated filters instead.

        Returns:
            set[str]: Set of award type codes from filters, or empty set if none.
        """
        for filter_obj in self._filter_objects:
            filter_dict = filter_obj.to_dict()
            if "award_type_codes" in filter_dict:
                return set(filter_dict["award_type_codes"])
        return set()

    def _validate_single_award_type_category(self, new_codes: set[str]) -> None:
        """
        Validate that only one category of award types is present.

        USAspending API does not support mixing different award type categories
        (e.g., contracts and grants) in a single query.

        Args:
            new_codes: New award type codes being added to the query.

        Raises:
            ValidationError: If the new codes would mix different award type
                categories with existing codes.

        Example:
            >>> # This would raise ValidationError:
            >>> search.award_type_codes("A", "02")  # Contract + Grant
        """
        all_codes = self._get_award_type_codes() | new_codes
        categories = categories_for_codes(all_codes)

        if len(categories) > 1:
            category_names = [category.group for category in categories]
            raise ValidationError(
                f"Cannot mix different award type categories: {', '.join(category_names)}. "
                "Use separate queries for each award type category."
            )

    def _compute_raw_count(self) -> int:
        """
        Get the total count of results without fetching all items.

        This method uses the /search/spending_by_award_count/ endpoint to
        efficiently retrieve counts without downloading full result data.

        Returns:
            int: The total number of matching awards for the selected award type category.

        Raises:
            ValidationError: If award_type_codes filter is not set.

        Example:
            >>> contracts = client.awards.search().contracts().fiscal_year(2024)
            >>> total = contracts.count()
            >>> print(f"Found {total} contracts in FY2024")
        """
        # Validate and aggregate once, then reuse for the count request.
        final_filters = self._require_award_type_filters()

        results = self.count_awards_by_type(filters=final_filters)
        category = self._get_award_type_category(self._get_award_type_codes())

        return results.get(category, 0)

    def count_awards_by_type(self, filters: dict[str, Any] | None = None) -> dict[str, int]:
        """
        Get counts of awards grouped by type category.

        This method calls the /search/spending_by_award_count/ endpoint to get
        counts for all award type categories matching the current filters.

        Args:
            filters: Pre-aggregated filter payload. Callers that already built
                one pass it here rather than aggregating a second time.

        Returns:
            dict[str, int]: Dictionary mapping award type categories
                ('contracts', 'grants', 'loans', etc.) to their counts.

        Example:
            >>> search = client.awards.search().fiscal_year(2024)
            >>> counts = search.count_awards_by_type()
            >>> print(counts)  # {'contracts': 1234, 'grants': 567, ...}
        """
        endpoint = "/search/spending_by_award_count/"
        final_filters = self._aggregate_filters() if filters is None else filters

        payload = {"filters": final_filters, **self._SPENDING_LEVEL_PAYLOAD}

        log_query_execution(
            logger,
            f"{type(self).__name__}.count_awards_by_type",
            self._filter_objects,
            endpoint,
        )

        # Send the request to the count endpoint
        response = self._client._make_request("POST", endpoint, json=payload)
        return response.get("results", {})

    def _get_award_type_category(self, award_type_codes: set[str]) -> str:
        """
        Determine the award type category from award type codes.

        Args:
            award_type_codes: Set of award type codes (e.g., {'A', 'B', 'C'}).

        Returns:
            str: The category name as used in the count endpoint response
                (e.g., 'contracts', 'grants', 'loans').

        Raises:
            ValidationError: If no valid award type category is found.
        """
        for category in categories_for_codes(award_type_codes):
            return category.api_count_key

        # Fail hard if no valid award type category is found
        raise ValidationError("No valid award type category found. ")

    def _get_fields(self) -> list[str]:
        """
        Determine the list of fields to request based on award type filters.

        The API returns different fields depending on the award type:
        - Contracts (A, B, C, D): Include contract-specific fields like PSC, NAICS
        - IDVs (IDV_*): Include IDV-specific fields like Last Date to Order
        - Loans (07, 08, F003, F004): Include loan-specific fields like Loan Value,
          Subsidy Cost
        - Grants/Assistance: Include assistance fields like CFDA Number, SAI Number

        Returns:
            list[str]: List of field names to request from the API, combining
                base Award fields with type-specific fields.
        """
        # Start with base fields from Award model
        base_fields = Award.SEARCH_FIELDS.copy()

        # Each matching category names the model that owns its extra fields.
        additional_fields = []
        for category in categories_for_codes(self._get_award_type_codes()):
            model = model_for_name(category.search_fields_model)
            additional_fields.extend(
                field for field in model.SEARCH_FIELDS if field not in base_fields
            )

        # Combine base fields with additional fields, removing duplicates
        all_fields = base_fields + additional_fields
        return list(dict.fromkeys(all_fields))  # Remove duplicates while preserving order

    def order_by(self, field: str, direction: str = "desc") -> AwardsSearch:
        """
        Set the sort field and direction for query results.

        Args:
            field: The field name to sort by (case-sensitive, with spaces).
            direction: Sort direction - "asc" or "desc" (default: "desc").

        Common Sort Fields (All Award Types):
            "Award Amount": Total award value in dollars
            "Award ID": Unique award identifier (PIID/FAIN/URI)
            "Description": Award description text
            "Start Date": Award start date
            "Last Modified Date": When record was last updated
            "Recipient Name": Name of the recipient entity
            "Awarding Agency": Name of the awarding agency
            "Funding Agency": Name of the funding agency

        Contract-Specific Sort Fields:
            "NAICS Code": North American Industry Classification
            "PSC Code": Product/Service Code
            "Recipient DUNS": DUNS number (legacy identifier)
            "Recipient UEI": Unique Entity Identifier

        Loan-Specific Sort Fields:
            "Loan Value": Face value of the loan
            "Subsidy Cost": Original subsidy cost

        Grant/Assistance Sort Fields:
            "CFDA Number": Assistance Listing (CFDA) number
            "SAI Number": State Application Identifier

        Returns:
            AwardsSearch: A new instance with the ordering applied.

        Raises:
            ValidationError: If the field is not valid for the current
                award type configuration. Error message includes valid fields.

        Example:
            >>> # Sort contracts by award amount, highest first
            >>> results = client.awards.search().contracts().order_by("Award Amount", "desc")

            >>> # Sort by last modified date
            >>> recent = client.awards.search().grants().order_by("Last Modified Date", "desc")

        Note:
            Valid fields depend on the award type filter. Contract-specific
            fields only work with .contracts(), loan fields with .loans(), etc.
        """
        # Get the valid fields for the current award type configuration
        valid_fields = self._get_fields()

        # Tested twice on purpose: naming the categories is only worth doing on the
        # way to raising, and the call below always raises once inside this branch.
        if field not in valid_fields:
            award_types = self._get_award_type_codes()
            if award_types:
                category_names = [category.group for category in categories_for_codes(award_types)]
                category_str = (
                    ", ".join(category_names) if category_names else "selected award types"
                )
            else:
                category_str = "all award types (no type filter applied)"

            validate_sort_field(field, valid_fields, category_str)

        # The base validates the direction, so this passes it through unchecked.
        return super().order_by(field, direction)

    # ==========================================================================
    # Filter Methods
    # ==========================================================================

    def award_type_codes(self, *award_codes: str) -> AwardsSearch:
        """
        Filter by one or more award type codes.

        **This filter is required** - the API requires at least one award type code.

        Award type codes include:
        - Contracts: A, B, C, D
        - IDVs: IDV_A, IDV_B, IDV_B_A, IDV_B_B, IDV_B_C, IDV_C, IDV_D, IDV_E
        - Grants: 02, 03, 04, 05, F001, F002
        - Loans: 07, 08, F003, F004
        - Direct Payments: 06, 10, F006, F007
        - Other: 09, 11, -1, F005, F008, F009, F010

        Args:
            *award_codes: A sequence of award type codes.

        Returns:
            AwardsSearch: A new instance with the award type filter applied.

        Raises:
            ValidationError: If any award type code is invalid, or if mixing
                different award type categories (e.g., contracts and grants
                in the same query).

        Example:
            >>> # Search for specific contract types
            >>> contracts = client.awards.search().award_type_codes("A", "B", "C", "D")

            >>> # Project grants and cooperative agreements, in both code series
            >>> grants = client.awards.search().award_type_codes("04", "05", "F001", "F002")

            >>> # This will raise ValidationError (mixing categories):
            >>> # client.awards.search().award_type_codes("A", "02")  # Contract + Grant
        """
        new_codes = set(award_codes)

        validate_award_type_codes(new_codes)
        self._validate_single_award_type_category(new_codes)

        # Validate, then delegate, so the filter is built in exactly one place.
        return super().award_type_codes(*award_codes)

    def object_classes(self, *object_classes: str) -> AwardsSearch:
        """
        Filter by federal object class codes.

        Object classes categorize spending by the nature of the goods or services
        purchased (for example personnel compensation, travel, or supplies), as
        defined in Office of Management and Budget Circular A-11. Pass object class
        codes, not names: two-digit major group codes such as "10" (Personnel
        compensation and benefits) or "25" (Contractual services and supplies), or
        more specific codes such as "252".

        Args:
            *object_classes: One or more object class codes as strings.

        Returns:
            AwardsSearch: A new instance with the object class filter applied.

        Raises:
            ValidationError: If no object class code is provided.

        Note:
            Multiple codes use OR logic (matches any specified code). This filter is
            supported only by the award search endpoints and is not valid for subaward
            searches, so ``SubAwardsSearch`` raises ``ValidationError`` if it is used.
            The bulk download endpoint (``/download/search/``) ignores this filter, so
            a download built from a query using it will not be narrowed by object class.

        Example:
            >>> # Find National Aeronautics and Space Administration contracts for
            >>> # contractual services and supplies (major group "25")
            >>> awards = (
            ...     client.awards.search()
            ...     .contracts()
            ...     .agency("National Aeronautics and Space Administration")
            ...     .object_classes("25")
            ... )

            >>> # Combine multiple object class codes (OR logic)
            >>> awards = client.awards.search().contracts().object_classes("10", "252")
        """
        if not object_classes:
            raise ValidationError("At least one object class code is required")

        return self._with_filter(
            SimpleListFilter(key="object_classes", values=list(object_classes))
        )
