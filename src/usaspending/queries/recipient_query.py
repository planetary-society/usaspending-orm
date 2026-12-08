from __future__ import annotations

from typing import TYPE_CHECKING

from ..exceptions import ValidationError
from ..logging_config import USASpendingLogger
from ..utils.validations import normalize_recipient_id
from .filters import parse_fiscal_year
from .single_resource_base import SingleResourceBase

if TYPE_CHECKING:
    from ..client import USASpendingClient
    from ..models.recipient import Recipient

logger = USASpendingLogger.get_logger(__name__)


class RecipientQuery(SingleResourceBase):
    """Retrieve a single-recipient"""

    def __init__(self, client: USASpendingClient):
        super().__init__(client)

    @property
    def _endpoint(self) -> str:
        """Base endpoint for single recipient retrieval."""
        return "/recipient/"

    def find_by_id(
        self,
        recipient_id: str,
        year: int | str | None = None,
    ) -> Recipient:
        """
        Retrieve a recipient by unique identifier.

        Args:
            recipient_id: The unique recipient identifier (hash + level suffix,
                e.g., "abc123def-R" for a regular recipient or "abc123def-P" for parent).
            year: Optional fiscal year for recipient data. Can be:
                - An integer fiscal year (e.g., 2024)
                - "latest" to get the most recent fiscal year's data
                - "all" to get aggregated data across all years
                - None (default) to use the API's default behavior

        Returns:
            Recipient: A Recipient model instance with the requested data.

        Raises:
            ValidationError: If recipient_id is empty or year is invalid.

        Example:
            >>> # Get recipient with latest year data
            >>> recipient = client.recipients.find_by_id("abc123-R", year="latest")

            >>> # Get recipient with FY2024 data
            >>> recipient = client.recipients.find_by_id("abc123-R", year=2024)

            >>> # Get recipient with all years aggregated
            >>> recipient = client.recipients.find_by_id("abc123-R", year="all")
        """
        if not recipient_id:
            raise ValidationError("recipient_id is required")

        validated_year = None if year is None else self._validate_year(year)
        params = None if validated_year is None else {"year": validated_year}

        # Make API request
        response = self._get_resource(recipient_id, params=params)

        # Create model instance
        from ..models.recipient import Recipient

        # Parent links built from this record then load for the same year.
        return Recipient(response, client=self._client, year=validated_year)._mark_loaded()

    def _validate_year(self, year: int | str) -> str:
        """
        Validate and normalize the year parameter.

        Args:
            year: The year value to validate.

        Returns:
            str: The validated year as a string.

        Raises:
            ValidationError: If year is not a valid format.
        """
        # Handle special string values first
        if isinstance(year, str):
            year_lower = year.strip().lower()
            if year_lower in ("latest", "all"):
                return year_lower
            year = year.strip()

        # Use shared validation for numeric years (handles both int and numeric strings)
        validated_year = parse_fiscal_year(year)
        return str(validated_year)

    def _clean_resource_id(self, resource_id: str) -> str:
        """Clean recipient ID formats and whitespace."""
        cleaned_resource_id = super()._clean_resource_id(resource_id)
        return normalize_recipient_id(cleaned_resource_id)
