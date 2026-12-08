"""Shared behavior for procurement awards: contracts and IDVs."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ..utils.numbers import to_decimal
from .award import Award


class ProcurementAward(Award):
    """An award made through procurement, as opposed to financial assistance.

    Contracts and Indefinite Delivery Vehicles are both procurement instruments,
    so they share a PIID, the NAICS and PSC classification hierarchies, option
    values, and the latest contract transaction.
    """

    _AMOUNT_FIELDS = Award._OBLIGATION_FIELDS

    @property
    def piid(self) -> str | None:
        """Procurement Instrument Identifier (PIID).

        A unique identifier assigned to a federal contract, purchase order, basic
        ordering agreement, basic agreement, and blanket purchase agreement. It is
        used to track the contract, and any modifications or transactions related
        to it. After October 2017, it is between 13 and 17 digits, both letters
        and numbers.

        Returns:
            Optional[str]: The PIID, or None.
        """
        return self._typed_identifier("piid", "CONT_AWD_", "CONT_IDV_")

    @property
    def base_exercised_options(self) -> Decimal | None:
        """Value of the base contract and any exercised options.

        Summed from the award's associated transactions.

        Returns:
            Optional[Decimal]: The total base exercised options amount, or None.
        """
        return to_decimal(self._lazy_get("base_exercised_options", default=None))

    @property
    def base_and_all_options(self) -> Decimal | None:
        """Total value including options.

        For a contract, the mutually agreed upon total contract value including
        all options. For an IDV, this also includes the estimated value of all
        potential orders. For modifications, it reflects the change, positive or
        negative, of these values.

        Returns:
            Optional[Decimal]: The total base and all options amount, or None.
        """
        return to_decimal(self._lazy_get("base_and_all_options", default=None))

    def _classification(self, kind: str, field: str, *fallbacks: tuple[str, str]) -> str | None:
        """Read a classification from its hierarchy, transaction or search column.

        Args:
            kind: The classification family, ``"naics"`` or ``"psc"``.
            field: The field to read, such as ``"code"`` or ``"description"``.
            *fallbacks: Further field paths tried after the standard ones.

        Returns:
            Optional[str]: The classification value, or None.
        """
        return self._lazy_get(
            (kind, field),
            (f"{kind}_hierarchy", "base_code", field),
            (kind.upper(), field),
            *fallbacks,
        )

    @property
    def naics_code(self) -> str | None:
        """North American Industry Classification System (NAICS) code.

        Returns:
            Optional[str]: The NAICS code, or None.
        """
        return self._classification("naics", "code", ("latest_transaction_contract_data", "naics"))

    @property
    def naics_description(self) -> str | None:
        """North American Industry Classification System (NAICS) description.

        Returns:
            Optional[str]: The NAICS description, or None.
        """
        return self._classification(
            "naics", "description", ("latest_transaction_contract_data", "naics_description")
        )

    @property
    def psc_code(self) -> str | None:
        """Product/Service Code (PSC).

        Returns:
            Optional[str]: The PSC code, or None.
        """
        return self._classification("psc", "code")

    @property
    def psc_description(self) -> str | None:
        """Product/Service Code (PSC) description.

        Returns:
            Optional[str]: The PSC description, or None.
        """
        return self._classification("psc", "description")

    @property
    def psc_hierarchy(self) -> dict[str, Any] | None:
        """Product/Service Code (PSC) hierarchy information.

        Returns:
            Optional[Dict[str, Any]]: Dictionary containing PSC hierarchy data, or None.
        """
        return self._lazy_get("psc_hierarchy")

    @property
    def naics_hierarchy(self) -> dict[str, Any] | None:
        """North American Industry Classification System (NAICS) hierarchy.

        Returns:
            Optional[Dict[str, Any]]: Dictionary containing NAICS hierarchy data, or None.
        """
        return self._lazy_get("naics_hierarchy")

    @property
    def latest_transaction_contract_data(self) -> dict[str, Any] | None:
        """Latest contract transaction data with procurement-specific details.

        Returns:
            Optional[Dict[str, Any]]: Dictionary containing latest transaction data, or None.
        """
        return self._lazy_get("latest_transaction_contract_data")
