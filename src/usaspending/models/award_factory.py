"""Factory for creating appropriate Award subclass instances."""

from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING, Any

from ..exceptions import ValidationError
from .award_identifier import parse_award_identifier
from .award_types import category_for_singular, get_award_group

if TYPE_CHECKING:
    from collections.abc import Mapping

    from .award import Award
    from .base_model import _ModelClient


@lru_cache(maxsize=1)
def _model_classes() -> Mapping[str, type[Award]]:
    """Bind ``AwardCategory.model_name`` values to their model classes.

    The registry stores the class *name* because the models import the registry,
    so it cannot import them back. This is the one place those names are
    resolved. Imports are deferred to break the cycle, and the result is cached
    so the resolution is paid once per process rather than per award.

    Returns:
        Mapping[str, type[Award]]: Model class by registry ``model_name``.
    """
    from types import MappingProxyType

    from .contract import Contract
    from .grant import Grant
    from .idv import IDV
    from .loan import Loan

    return MappingProxyType({"Contract": Contract, "IDV": IDV, "Grant": Grant, "Loan": Loan})


def model_for_name(model_name: str | None) -> type[Award]:
    """Resolve a registry ``model_name`` to its model class.

    Args:
        model_name: Name from :attr:`AwardCategory.model_name` or
            :attr:`AwardCategory.search_fields_model`, or None.

    Returns:
        type[Award]: The named model class, or the base ``Award`` when the name
        is None or unrecognized.
    """
    from .award import Award

    if model_name is None:
        return Award
    return _model_classes().get(model_name, Award)


def _award_class(data: dict[str, Any] | str) -> type[Award]:
    """Choose the model from API type information or an unambiguous procurement ID.

    Args:
        data: An API record or a generated unique award identifier.

    Returns:
        type[Award]: The most specific award model the input supports.
    """
    award_id = data
    if isinstance(data, dict):
        group = get_award_group(data.get("category", "")) or get_award_group(
            data.get("type") or data.get("award_type") or ""
        )
        category = category_for_singular(group)
        if category:
            return model_for_name(category.model_name)
        award_id = data.get("generated_unique_award_id") or data.get("generated_internal_id")

    if isinstance(award_id, str) and parse_award_identifier(award_id):
        if award_id.startswith("CONT_AWD_"):
            return model_for_name("Contract")
        if award_id.startswith("CONT_IDV_"):
            return model_for_name("IDV")
    return model_for_name(None)


def create_award(data_or_id: dict[str, Any] | str, client: _ModelClient) -> Award:
    """Build the most specific award model supported by the supplied data.

    Args:
        data_or_id: An API record or a generated unique award identifier.
        client: The session used for subsequent detail and relationship requests.

    Returns:
        An award whose subtype reflects the known category, type or identifier.

    Raises:
        ValidationError: If the input is neither a dictionary nor an identifier.
    """
    if not isinstance(data_or_id, (dict, str)):
        raise ValidationError("Award factory expects a dict or an award_id string")
    return _award_class(data_or_id)(data_or_id, client)
