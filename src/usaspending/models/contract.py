"""Contract award model for USASpending data."""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from .award import Award
from .procurement_award import ProcurementAward

if TYPE_CHECKING:
    from ..queries.subawards_search import SubAwardsSearch


class Contract(ProcurementAward):
    """Contract award type including definitive contracts and purchase orders."""

    # Download type for bulk download API
    _download_type = "contract"

    TYPE_FIELDS: ClassVar[list[str]] = [
        "piid",
        "base_exercised_options",
        "base_and_all_options",
        "contract_award_type",
        "naics_code",
        "naics_description",
        "naics_hierarchy",
        "psc_code",
        "psc_description",
        "psc_hierarchy",
        "latest_transaction_contract_data",
    ]

    SEARCH_FIELDS: ClassVar[list[str]] = [
        *Award.SEARCH_FIELDS,
        "Start Date",
        "End Date",
        "Award Amount",
        "Total Outlays",
        "Contract Award Type",
        "NAICS",
        "PSC",
    ]

    @property
    def contract_award_type(self) -> str | None:
        """Contract award type description.

        Returns:
            Optional[str]: The contract award type description, or None.
        """
        return self.type_description

    @property
    def subawards(self) -> SubAwardsSearch:
        """Get subawards query builder for this contract award with appropriate award type filters.

        Automatically applies contract award type filters.

        Examples:
            >>> contract.subawards.count()  # Get count without loading all data
            >>> contract.subawards.limit(10).all()  # Get first 10 subawards
            >>> contract.subawards.all()  # Every subaward, as a list

        Returns:
            SubAwardsSearch: A query builder object for subawards.
        """
        from .award_types import CONTRACT_CODES

        return self._client.subawards.award_id(self.generated_unique_award_id).award_type_codes(
            *CONTRACT_CODES
        )
