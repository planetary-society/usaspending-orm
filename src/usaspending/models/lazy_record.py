# usaspending/models/lazy_record.py
from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar, TypeVar, Union

from ..exceptions import APIError, HTTPError
from .base_model import ClientAwareModel

if TYPE_CHECKING:
    from .base_model import _ModelClient

_FieldPath = Union[str, tuple[Union[str, int], ...]]
_MISSING = object()
_RecordT = TypeVar("_RecordT", bound="LazyRecord")


def _read_path(data: dict[str, Any], path: _FieldPath) -> Any:
    """Read a field, distinguishing an absent key from a reported null.

    Args:
        data: The record payload to read.
        path: A top-level key, or a tuple of keys and list indexes to follow.

    Returns:
        Any: The value, None when the path crosses a null, or ``_MISSING``
        when a key or index is absent.
    """
    if isinstance(path, str):
        return data.get(path, _MISSING)
    value: Any = data
    for key in path:
        if value is None:
            return None
        if (isinstance(key, int) and isinstance(value, list) and 0 <= key < len(value)) or (
            isinstance(value, dict) and key in value
        ):
            value = value[key]
        else:
            return _MISSING
    return value


class LazyRecord(ClientAwareModel):
    """A record that may hold part of its data and loads the rest once.

    A record built from another response (a search row, a nested object, a
    parent stub) holds only what that response reported. Reading a field it
    lacks loads the record's own detail once. Whether a null it holds is final
    depends on :attr:`_PARTIAL_NULLS_LOAD`. Once detail has loaded, or for a
    record built from its own detail response (see :meth:`_mark_loaded`), every
    value is final, null included.
    """

    #: Statuses with which a detail endpoint says the record is not there: the id
    #: resolved to nothing, or was not an id it accepts.
    _ABSENT_RECORD_STATUSES: ClassVar[frozenset[int]] = frozenset({400, 404, 422})

    #: Whether a null held before detail loads is unknown, and so loads detail.
    #: True where partial payloads are copies of this record's own detail (an
    #: award search row). False where they come from another record's scope (a
    #: recipient or agency inside an award), whose nulls are real.
    _PARTIAL_NULLS_LOAD: ClassVar[bool] = False

    def __init__(self, data: dict[str, Any], client: _ModelClient):
        """Initialize LazyRecord.

        Args:
            data: Initial data dictionary.
            client: The USASpendingClient instance.
        """
        super().__init__(data, client)
        self._details_fetched = False
        self._detail_keys: frozenset[str] = frozenset()

    def _mark_loaded(self: _RecordT) -> _RecordT:
        """Mark a record built from its own detail response as complete.

        Returns:
            The same record, whose values are now all final.
        """
        self._detail_keys = frozenset(self._data)
        self._details_fetched = True
        return self

    def _ensure_details(self) -> None:
        """Fetch full details using the client if not already fetched.

        The flag is latched once :meth:`_fetch_details` returns, including when it
        returns None because there is definitively nothing to fetch, such as a
        record built without an id. A fetch that raises leaves the flag unset, so
        the next property access tries again; a record that latched on failure
        would answer None for every later read of every lazy property instead.
        """
        if self._details_fetched:
            return

        new_data = self._fetch_details()
        if new_data:
            self._apply_details(new_data)
        self._details_fetched = True

    def _apply_details(self, data: dict[str, Any]) -> None:
        """Merge a successfully fetched detail response.

        Args:
            data: The detail response, whose keys then take precedence.
        """
        self._data.update(data)
        self._detail_keys = frozenset(data)

    def fetch_all_details(self) -> None:
        """Load this record's detail payload once.

        Embedded data remains available after close. Separate resources and
        related collections may still need their own requests.

        Example:
            with USASpendingClient() as client:
                awards = client.awards.search().limit(10).all()
                for award in awards:
                    award.fetch_all_details()  # Fetch all lazy data
            # Now safe to use awards outside the context
            print(awards[0].subaward_count)

        Raises:
            DetachedInstanceError: If the client session is already closed.
        """
        self._ensure_details()

    def _fetch_details(self) -> dict[str, Any] | None:
        """Fetch details from the source.

        Override this method in subclasses to implement the specific
        fetching logic.

        The contract is narrow: return a plain dict of raw API fields, obtained
        **without constructing another model of this same type**. ``_ensure_details``
        merges the result into ``self._data``, so building a sibling model just to
        read its ``raw()`` wastes a construction and, for types whose own
        properties lazy-load, risks recursing back into this method.

        Return None only when the record is definitively absent: no id to fetch
        with, or an API response saying no such record. Raise anything else; see
        :meth:`_is_absent_record`.

        Returns:
            Optional[Dict[str, Any]]: The fetched data dictionary, or None.

        Raises:
            NotImplementedError: If not implemented in subclass.
        """
        raise NotImplementedError

    @staticmethod
    def _is_absent_record(error: Exception) -> bool:
        """Report whether the API answered that the record does not exist.

        Only such an answer may be reported as absent data, because
        :meth:`_ensure_details` latches on it and the model will never ask again.
        Everything else, from a closed session to a connection that never reached
        the API, says nothing about the record and belongs to the caller. The list
        is deliberately of answers rather than of failures: an unrecognized failure
        must surface rather than become a silent None.

        Args:
            error: The exception raised while fetching details.

        Returns:
            bool: True if the API's response was that there is no such record.
        """
        status = getattr(error, "status_code", None)
        return (
            isinstance(error, (APIError, HTTPError))
            and status in LazyRecord._ABSENT_RECORD_STATUSES
        )

    def _local_value(self, paths: tuple[_FieldPath, ...]) -> Any:
        """Prefer fields supplied by detail, including null, over partial data.

        Args:
            paths: Field paths tried in order.

        Returns:
            Any: The first detail value, else the first partial value, or
            ``_MISSING`` when no path is present locally.
        """
        partial = _MISSING
        detail = _MISSING
        for path in paths:
            value = _read_path(self._data, path)
            if value is _MISSING:
                continue
            key = path if isinstance(path, str) else path[0]
            if key in self._detail_keys:
                if value is not None:
                    return value
                detail = None
            elif partial is _MISSING or partial is None:
                partial = value
        return partial if detail is _MISSING else detail

    def _is_final(self, value: Any, loaded: bool) -> bool:
        """Whether a local value answers a read without loading detail.

        Args:
            value: The result of :meth:`_local_value`.
            loaded: Whether detail had loaded before ``value`` was read.

        Returns:
            bool: True once detail has loaded, or for a reported value; for a
            reported null, as :attr:`_PARTIAL_NULLS_LOAD` says.
        """
        if loaded:
            return True
        if value is _MISSING:
            return False
        if value is None:
            return not self._PARTIAL_NULLS_LOAD
        return True

    def _lazy_get(self, *keys: _FieldPath, default: Any = None) -> Any:
        """Read the first value among ``keys``, loading detail once if needed.

        Args:
            *keys: Field paths tried in order: top-level keys, or tuples of keys
                and list indexes.
            default: The value returned when every path is absent or null.

        Returns:
            Any: The resolved value, or ``default``.
        """
        # Read the flag first: a load finishing on another thread after the
        # local read must still send this read back for the new value.
        loaded = self._details_fetched
        value = self._local_value(keys)
        if not self._is_final(value, loaded):
            self._ensure_details()
            value = self._local_value(keys)
        return default if value is _MISSING or value is None else value
