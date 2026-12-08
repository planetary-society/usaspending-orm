"""Loan award model for USASpending data."""

from __future__ import annotations

from decimal import Decimal
from typing import ClassVar

from ..utils.numbers import to_decimal
from .award import Award
from .grant import Grant


class Loan(Grant):
    """Financial assistance award whose face value is separate from its obligation."""

    _AMOUNT_FIELDS = ("total_loan_value", "Loan Value", "Loan Amount")

    TYPE_FIELDS: ClassVar[list[str]] = [
        "fain",
        "uri",
        "total_subsidy_cost",
        "total_loan_value",
        "cfda_info",
        "cfda_number",
        "primary_cfda_info",
        "sai_number",
    ]

    SEARCH_FIELDS: ClassVar[list[str]] = [
        *Award.SEARCH_FIELDS,
        "Issued Date",
        "Loan Value",
        "Subsidy Cost",
        "SAI Number",
        "CFDA Number",
        "Assistance Listings",
        "primary_assistance_listing",
    ]

    @property
    def total_subsidy_cost(self) -> Decimal | None:
        """Total of the original loan subsidy cost from associated transactions.

        Returns:
            Optional[Decimal]: The total subsidy cost, or None.
        """
        return to_decimal(self._lazy_get("total_subsidy_cost", "Subsidy Cost"))

    @property
    def total_loan_value(self) -> Decimal | None:
        """Total of the face value loan guarantee from associated transactions.

        Returns:
            Optional[Decimal]: The total loan value, or None.
        """
        return self.award_amount
