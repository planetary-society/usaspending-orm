"""Tests for BaseModel functionality."""

from __future__ import annotations

from functools import cached_property
from unittest.mock import Mock

import pytest

from tests.mocks import MockUSASpendingClient
from usaspending.exceptions import DetachedInstanceError, ValidationError
from usaspending.models.award_account import AwardAccount
from usaspending.models.base_model import BaseModel, ClientAwareModel, PartialModel
from usaspending.models.federal_account import FederalAccount
from usaspending.models.funding import Funding
from usaspending.models.lazy_record import LazyRecord
from usaspending.models.subaward import SubAward
from usaspending.models.treasury_account_symbol import TreasuryAccountSymbol


class TestBaseModelGetValue:
    """Test the get_value() method of BaseModel."""

    def test_get_value_returns_first_truthy_value(self):
        """Test that get_value returns the first truthy value from a list of keys."""
        data = {"key1": None, "key2": "value2", "key3": "value3"}
        model = BaseModel(data)

        result = model.get_value(["key1", "key2", "key3"])
        assert result == "value2"

    def test_get_value_with_single_key_as_string(self):
        """Test that get_value works with a single key passed as string."""
        data = {"key1": "value1"}
        model = BaseModel(data)

        result = model.get_value("key1")
        assert result == "value1"

    def test_get_value_with_single_key_as_list(self):
        """Test that get_value works with a single key passed as list."""
        data = {"key1": "value1"}
        model = BaseModel(data)

        result = model.get_value(["key1"])
        assert result == "value1"

    def test_get_value_does_not_return_default_when_all_keys_falsy(self):
        """Test that get_value doest not return default when all keys have falsy values."""
        data = {"key1": None, "key2": "", "key3": 0}
        model = BaseModel(data)

        result = model.get_value(["key1", "key2", "key3"], default="default_value")
        assert result == ""

    def test_get_value_returns_default_when_keys_missing(self):
        """Test that get_value returns default when keys don't exist."""
        data = {"existing_key": "value"}
        model = BaseModel(data)

        result = model.get_value(["missing1", "missing2"], default="default_value")
        assert result == "default_value"

    def test_get_value_returns_none_default_when_not_specified(self):
        """Test that get_value returns None when no default is specified and all values are None."""
        data = {"key1": None, "key2": None}
        model = BaseModel(data)

        result = model.get_value(["key1", "key2", "missing_key"])
        assert result is None

    def test_get_value_does_not_skip_falsy_values(self):
        """Test that get_value skips falsy values and returns the first truthy value."""
        data = {
            "key1": None,
            "key2": "",  # Empty string (falsy)
            "key3": 0,  # Zero (falsy)
            "key4": False,  # False boolean (falsy)
            "key5": [],  # Empty list (falsy)
            "key6": {},  # Empty dict (falsy)
            "key7": "truthy_value",
        }
        model = BaseModel(data)

        # Should skip all falsy values and return the truthy one
        result = model.get_value(["key1", "key2", "key3", "key4", "key5", "key6", "key7"])
        assert result == ""

        # False value should be returned
        result = model.get_value(["key3", "key7"])
        assert not result

        # Default only applies to missing or "None" values:
        data = {"key2": None}
        model = BaseModel(data)

        result = model.get_value(["key1", "key2"], default="default_value")
        assert result == "default_value"

    def test_get_value_with_mixed_existing_and_missing_keys(self):
        """Test get_value with a mix of existing and missing keys."""
        data = {"key2": "found_value", "key4": "another_value"}
        model = BaseModel(data)

        result = model.get_value(["missing1", "key2", "missing2", "key4"])
        assert result == "found_value"

    def test_get_value_raises_error_with_non_dict_data(self):
        """Test that get_value raises TypeError when _data is not a dict."""
        # BaseModel should handle this, but let's test the error condition
        model = BaseModel(None)  # This sets _data to {}
        model._data = "not_a_dict"  # Force non-dict data

        with pytest.raises(TypeError, match="Empty object data"):
            model.get_value(["key1"])

    def test_get_value_with_empty_keys_list(self):
        """Test get_value with an empty list of keys."""
        data = {"key1": "value1"}
        model = BaseModel(data)

        result = model.get_value([], default="default_value")
        assert result == "default_value"

    def test_get_value_with_complex_data_types(self):
        """Test get_value with complex data types as values."""
        nested_dict = {"nested": "value"}
        nested_list = [1, 2, 3]

        data = {
            "key1": None,
            "dict_key": nested_dict,
            "list_key": nested_list,
            "int_key": 42,
            "float_key": 3.14,
        }
        model = BaseModel(data)

        # Should return the nested dict
        result = model.get_value(["key1", "dict_key"])
        assert result == nested_dict

        # Should return the nested list
        result = model.get_value(["key1", "list_key"])
        assert result == nested_list

        # Should return the integer
        result = model.get_value(["key1", "int_key"])
        assert result == 42

        # Should return the float
        result = model.get_value(["key1", "float_key"])
        assert result == 3.14

    def test_get_value_key_order_matters(self):
        """Test that get_value respects the order of keys."""
        data = {"key1": "first_value", "key2": "second_value", "key3": "third_value"}
        model = BaseModel(data)

        # Should return first_value (key1 comes first)
        result = model.get_value(["key1", "key2", "key3"])
        assert result == "first_value"

        # Should return second_value (key2 comes first in this list)
        result = model.get_value(["key2", "key1", "key3"])
        assert result == "second_value"

    def test_get_value_with_falsy_and_missing_keys(self):
        """Test get_value with a combination of falsy values and missing keys."""
        data = {"key1": None, "key2": "", "key4": "found_value"}
        model = BaseModel(data)

        # key1 exists but is None, key2 exists but is empty, key3 doesn't exist, key4 has a truthy value
        result = model.get_value(["key1", "key2", "key3", "key4"], default="default")
        assert result == ""


class TestPartialModel:
    """A partial payload completes itself once, only when a read needs it."""

    def test_supplied_value_does_not_fill(self):
        fill = Mock(return_value={"b": 2})
        model = PartialModel({"a": 1}, fill)

        assert model.get_value("a") == 1
        fill.assert_not_called()

    @pytest.mark.parametrize("data", [{}, {"b": None}])
    def test_absent_or_null_value_fills_once(self, data):
        fill = Mock(return_value={"b": 2, "c": 3})
        model = PartialModel(data, fill)

        assert model.get_value("b") == 2
        assert model.get_value("c") == 3
        assert model.get_value("d", default="none") == "none"
        fill.assert_called_once()

    def test_fill_leaves_a_shared_payload_untouched(self):
        source = {"a": 1}
        model = PartialModel(source, Mock(return_value={"b": 2}))

        assert model.get_value("b") == 2
        assert source == {"a": 1}

    def test_failed_fill_is_retried(self):
        fill = Mock(side_effect=[RuntimeError("down"), {"b": 2}])
        model = PartialModel({}, fill)

        with pytest.raises(RuntimeError):
            model.get_value("b")
        assert model.get_value("b") == 2

    def test_local_view_never_fills(self):
        fill = Mock()
        model = PartialModel({"a": 1}, fill)

        assert model._local().get_value("b") is None
        fill.assert_not_called()


class TestBaseModelOtherMethods:
    """Test other methods of BaseModel for completeness."""

    def test_raw_property(self):
        """Test that raw property returns the _data dict."""
        data = {"key": "value"}
        model = BaseModel(data)

        assert model.raw == data
        assert model.raw is model._data

    def test_to_dict_method(self):
        """Test that to_dict returns the _data dict."""
        data = {"key": "value"}
        model = BaseModel(data)

        assert model.to_dict() == data
        assert model.to_dict() is model._data

    def test_init_with_none_data(self):
        """Test BaseModel initialization with None data."""
        model = BaseModel(None)

        assert model._data == {}
        assert model.raw == {}
        assert model.to_dict() == {}

    def test_init_with_empty_data(self):
        """Test BaseModel initialization with empty dict."""
        model = BaseModel({})

        assert model._data == {}
        assert model.raw == {}
        assert model.to_dict() == {}


class TestBaseModelValidation:
    """Test the validate_init_data() method of BaseModel."""

    def test_validate_init_data_with_none_raises_error(self):
        """Test that validate_init_data raises ValidationError with None input."""
        with pytest.raises(ValidationError, match="Test data cannot be None"):
            BaseModel.validate_init_data(None, "Test")

    def test_validate_init_data_with_empty_string_raises_error(self):
        """Test that validate_init_data raises ValidationError with empty string when string ID allowed."""
        with pytest.raises(ValidationError, match="Test ID cannot be empty"):
            BaseModel.validate_init_data("", "Test", id_field="test_id", allow_string_id=True)

    def test_validate_init_data_with_whitespace_string_raises_error(self):
        """Test that validate_init_data raises ValidationError with whitespace-only string."""
        with pytest.raises(ValidationError, match="Test ID cannot be empty"):
            BaseModel.validate_init_data(
                "   \t\n  ", "Test", id_field="test_id", allow_string_id=True
            )

    def test_validate_init_data_with_string_when_not_allowed_raises_error(self):
        """Test that validate_init_data raises ValidationError when string ID not allowed."""
        with pytest.raises(ValidationError, match="Test expects dict, got str"):
            BaseModel.validate_init_data("test-id", "Test", allow_string_id=False)

    def test_validate_init_data_with_invalid_type_raises_error(self):
        """Test that validate_init_data raises ValidationError with invalid types."""
        invalid_inputs = [
            ([], "list"),
            (123, "int"),
            (3.14, "float"),
            (True, "bool"),
            (set(), "set"),
        ]

        for invalid_input, expected_type in invalid_inputs:
            with pytest.raises(
                ValidationError,
                match=f"Test expects dict or string, got {expected_type}",
            ):
                BaseModel.validate_init_data(
                    invalid_input, "Test", id_field="test_id", allow_string_id=True
                )

    def test_validate_init_data_with_valid_dict_returns_copy(self):
        """Test that validate_init_data returns a copy of valid dict input."""
        original_data = {"key": "value", "other": 123}
        result = BaseModel.validate_init_data(original_data, "Test")

        assert result == original_data
        assert result is not original_data  # Should be a copy

        # Modify original to verify it's a copy
        original_data["new_key"] = "new_value"
        assert "new_key" not in result

    def test_validate_init_data_with_valid_string_id_creates_dict(self):
        """Test that validate_init_data converts string ID to dict when allowed."""
        result = BaseModel.validate_init_data(
            "test-123", "Test", id_field="test_id", allow_string_id=True
        )

        assert result == {"test_id": "test-123"}
        assert isinstance(result, dict)

    def test_validate_init_data_without_id_field_raises_error(self):
        """Test that validate_init_data raises error when string provided but no id_field specified."""
        with pytest.raises(ValidationError, match="Test expects dict, got str"):
            BaseModel.validate_init_data("test-123", "Test", allow_string_id=True)

    def test_validate_init_data_with_empty_dict_returns_copy(self):
        """Test that validate_init_data handles empty dict correctly."""
        result = BaseModel.validate_init_data({}, "Test")

        assert result == {}
        assert isinstance(result, dict)

    def test_validate_init_data_error_messages_are_descriptive(self):
        """Test that validate_init_data provides helpful error messages."""
        # Test None error message
        with pytest.raises(
            ValidationError,
            match=r"Recipient data cannot be None.*API or caching issue",
        ):
            BaseModel.validate_init_data(None, "Recipient")

        # Test empty string error message
        with pytest.raises(ValidationError, match="Award ID cannot be empty or whitespace"):
            BaseModel.validate_init_data("", "Award", id_field="award_id", allow_string_id=True)

        # Test type mismatch error message
        with pytest.raises(ValidationError, match="Agency expects dict, got list"):
            BaseModel.validate_init_data([], "Agency")

    def test_validate_init_data_preserves_dict_contents(self):
        """Test that validate_init_data preserves all dict contents including None values."""
        original_data = {
            "id": "test-123",
            "name": "Test Name",
            "optional_field": None,
            "empty_list": [],
            "empty_dict": {},
            "zero": 0,
            "false": False,
        }

        result = BaseModel.validate_init_data(original_data, "Test")

        assert result == original_data
        assert all(key in result for key in original_data)
        assert result["optional_field"] is None
        assert result["empty_list"] == []
        assert result["empty_dict"] == {}
        assert result["zero"] == 0
        assert result["false"] is False

    def test_validate_init_data_with_different_model_names(self):
        """Test that validate_init_data uses correct model name in error messages."""
        test_cases = [
            ("Recipient", "Recipient data cannot be None"),
            ("Award", "Award data cannot be None"),
            ("Agency", "Agency data cannot be None"),
            ("CustomModel", "CustomModel data cannot be None"),
        ]

        for model_name, expected_message in test_cases:
            with pytest.raises(ValidationError, match=expected_message):
                BaseModel.validate_init_data(None, model_name)

    def test_validate_init_data_string_id_with_special_characters(self):
        """Test that validate_init_data handles string IDs with special characters."""
        special_ids = [
            "abc123-def456",
            "test_id_with_underscores",
            "id.with.dots",
            "id@with@symbols",
            "id with spaces",  # This should work - whitespace validation is only for empty/whitespace-only
            "urn:uuid:12345678-1234-5678-9012-123456789abc",
        ]

        for test_id in special_ids:
            result = BaseModel.validate_init_data(
                test_id, "Test", id_field="test_id", allow_string_id=True
            )
            assert result == {"test_id": test_id}


class TestClientAwareModel:
    """Test the ClientAwareModel class and DetachedInstanceError."""

    def test_init_requires_client(self) -> None:
        """Test that ClientAwareModel requires a client instance."""
        with pytest.raises(ValidationError, match="requires a USASpendingClient instance"):
            ClientAwareModel({"test": "data"}, None)

    def test_client_property_with_active_client(self):
        """Test that _client property returns client when active."""
        from unittest.mock import Mock

        mock_client = Mock()
        mock_client._closed = False

        model = ClientAwareModel({"test": "data"}, mock_client)
        assert model._client == mock_client

    def test_client_property_raises_error_when_client_closed(self):
        """Test that _client property raises DetachedInstanceError when client is closed."""
        from unittest.mock import Mock

        mock_client = Mock()
        mock_client._closed = True

        model = ClientAwareModel({"test": "data"}, mock_client)

        with pytest.raises(
            DetachedInstanceError,
            match="the USASpendingClient session is closed",
        ):
            _ = model._client

    def test_client_property_raises_error_when_client_garbage_collected(self):
        """Test that _client property raises DetachedInstanceError when client is garbage collected."""
        from unittest.mock import Mock

        mock_client = Mock()
        mock_client._closed = False

        model = ClientAwareModel({"test": "data"}, mock_client)

        # Delete the client to simulate garbage collection
        del mock_client

        with pytest.raises(
            DetachedInstanceError,
            match="the USASpendingClient has been garbage collected",
        ):
            _ = model._client

    def test_error_message_includes_model_class_name(self):
        """Test that DetachedInstanceError message includes the model class name."""
        from unittest.mock import Mock

        mock_client = Mock()
        mock_client._closed = True

        # Create a custom subclass to test class name in error
        class CustomModel(ClientAwareModel):
            pass

        model = CustomModel({"test": "data"}, mock_client)

        with pytest.raises(
            DetachedInstanceError,
            match="Cannot access CustomModel properties",
        ):
            _ = model._client

    def test_error_message_provides_helpful_guidance(self):
        """Test that DetachedInstanceError provides helpful guidance to users."""
        from unittest.mock import Mock

        mock_client = Mock()
        mock_client._closed = True

        model = ClientAwareModel({"test": "data"}, mock_client)

        with pytest.raises(
            DetachedInstanceError,
            match="Access all lazy-loaded properties within the 'with' block",
        ):
            _ = model._client


class TestReattachMethod:
    """Test the reattach() method for ClientAwareModel."""

    def test_reattach_updates_client_reference(self):
        """Test that reattach() updates the client reference."""
        from unittest.mock import Mock

        mock_client1 = Mock()
        mock_client1._closed = False

        mock_client2 = Mock()
        mock_client2._closed = False

        model = ClientAwareModel({"test": "data"}, mock_client1)
        assert model._client == mock_client1

        # Reattach to new client
        model.reattach(mock_client2)
        assert model._client == mock_client2

    def test_reattached_object_can_access_lazy_properties(self):
        """Test that reattached objects can access lazy-loaded properties."""
        from unittest.mock import Mock

        # Create model with first client
        mock_client1 = Mock()
        mock_client1._closed = False
        model = ClientAwareModel({"test": "data"}, mock_client1)

        # Close first client
        mock_client1._closed = True

        # Reattach to new client
        mock_client2 = Mock()
        mock_client2._closed = False
        model.reattach(mock_client2)

        # Should now work
        assert model._client == mock_client2

    def test_reattach_with_closed_client_raises_error(self):
        """Test that reattaching to a closed client raises DetachedInstanceError."""
        from unittest.mock import Mock

        mock_client1 = Mock()
        mock_client1._closed = False

        mock_client2 = Mock()
        mock_client2._closed = True

        model = ClientAwareModel({"test": "data"}, mock_client1)

        with pytest.raises(
            DetachedInstanceError,
            match=r"Cannot reattach.*to a closed client",
        ):
            model.reattach(mock_client2)

    def test_reattach_non_recursive_skips_nested_objects(self):
        """Test that non-recursive reattach doesn't affect nested objects."""
        from unittest.mock import Mock

        from usaspending.models.lazy_record import LazyRecord

        # Create nested LazyRecord
        class TestLazyRecord(LazyRecord):
            def _fetch_details(self):
                return {}

        mock_client1 = Mock()
        mock_client1._closed = False

        parent = ClientAwareModel({"test": "data"}, mock_client1)
        child = TestLazyRecord({"child": "data"}, mock_client1)

        # Manually set child as property (simulating relationship)
        parent._child = child

        # Reattach parent without recursive
        mock_client2 = Mock()
        mock_client2._closed = False
        parent.reattach(mock_client2, recursive=False)

        # Parent should be reattached
        assert parent._client == mock_client2

        # Child should still reference old client, and stay in place
        assert child._client == mock_client1
        assert parent._child is child

    def test_reattach_recursive_updates_nested_objects(self):
        """Test that recursive reattach updates nested LazyRecord objects."""
        from unittest.mock import Mock

        from usaspending.models.lazy_record import LazyRecord

        # Create nested LazyRecord
        class TestLazyRecord(LazyRecord):
            def _fetch_details(self):
                return {}

            @property
            def nested_child(self):
                """Property that returns a LazyRecord."""
                return self._nested_child if hasattr(self, "_nested_child") else None

        mock_client1 = Mock()
        mock_client1._closed = False

        parent = TestLazyRecord({"parent": "data"}, mock_client1)
        child = TestLazyRecord({"child": "data"}, mock_client1)

        # Set child as property
        parent._nested_child = child

        # Reattach with recursive=True
        mock_client2 = Mock()
        mock_client2._closed = False
        parent.reattach(mock_client2, recursive=True)

        # Both should be reattached
        assert parent._client == mock_client2
        assert child._client == mock_client2

    def test_reattach_handles_circular_references(self):
        """Test that reattach prevents infinite loops with circular references."""
        from unittest.mock import Mock

        from usaspending.models.lazy_record import LazyRecord

        class TestLazyRecord(LazyRecord):
            def _fetch_details(self):
                return {}

            @property
            def parent(self):
                return self._parent if hasattr(self, "_parent") else None

        mock_client1 = Mock()
        mock_client1._closed = False

        # Create circular reference
        obj1 = TestLazyRecord({"obj": "1"}, mock_client1)
        obj2 = TestLazyRecord({"obj": "2"}, mock_client1)

        obj1._parent = obj2
        obj2._parent = obj1

        # This should not cause infinite recursion
        mock_client2 = Mock()
        mock_client2._closed = False

        # Should complete without hanging
        obj1.reattach(mock_client2, recursive=True)

        # Both should be reattached
        assert obj1._client == mock_client2
        assert obj2._client == mock_client2

    def test_reattach_skips_values_that_hold_no_client(self):
        """Only models holding a client need rebinding, so only they are touched."""
        from unittest.mock import Mock

        from usaspending.models.base_model import BaseModel

        mock_client1 = Mock()
        mock_client1._closed = False

        parent = ClientAwareModel({"test": "data"}, mock_client1)

        # Add non-LazyRecord property
        parent._regular_model = BaseModel({"regular": "data"})
        parent._string_value = "test"
        parent._int_value = 123

        mock_client2 = Mock()
        mock_client2._closed = False

        # Recursive reattach should not affect non-LazyRecord properties
        parent.reattach(mock_client2, recursive=True)

        # Parent reattached
        assert parent._client == mock_client2

        # Other properties unchanged
        assert parent._regular_model._data == {"regular": "data"}
        assert parent._string_value == "test"
        assert parent._int_value == 123


class TestReattachReachesEveryClientAwareModel:
    """The walk must recognize what holds a client, not what loads lazily."""

    @pytest.mark.parametrize(
        "hold",
        [lambda model: model, lambda model: [model], lambda model: {"key": model}],
        ids=["bare", "list", "dict"],
    )
    def test_a_nested_model_is_rebound_even_when_it_is_not_lazy(self, hold):
        """ClientAwareModel is itself not a LazyRecord, so it proves the predicate.

        The container shape is the axis worth varying: the walk descends through
        mappings and sequences, and a cached level arrives as a list.
        """
        first, second = MockUSASpendingClient(), MockUSASpendingClient()
        parent = ClientAwareModel({"parent": "data"}, first)
        nested = ClientAwareModel({"nested": "data"}, first)
        parent._held = hold(nested)

        parent.reattach(second, recursive=True)

        assert nested._client is second

    def test_the_raw_payload_is_not_walked(self):
        """Models are built from `_data`, never stored in it, so it is skipped.

        Descending it would walk the whole API response node by node, which is 93%
        of the work of reattaching an award and half of it for an agency's TAS tree.
        This pins the boundary that makes skipping safe: a model placed in the raw
        payload, which nothing in the library does, would not be rebound.
        """
        first, second = MockUSASpendingClient(), MockUSASpendingClient()
        parent = ClientAwareModel({"nested": ClientAwareModel({}, first)}, first)

        parent.reattach(second, recursive=True)

        assert parent._client is second
        assert parent._data["nested"]._client is first

    def test_these_classes_hold_a_client_without_being_lazy(self):
        """The five the walk used to step over, pinned as a hierarchy fact.

        Asserted directly rather than by rebinding one of each, so it also fires if
        one of them later stops holding a client or becomes a lazy record, either of
        which changes whether the walk needs to reach it.
        """
        for model in (AwardAccount, FederalAccount, Funding, SubAward, TreasuryAccountSymbol):
            assert issubclass(model, ClientAwareModel)
            assert not issubclass(model, LazyRecord)


class _CachingModel(ClientAwareModel):
    """A model whose cached properties hold models, plain values and neither."""

    @cached_property
    def related(self) -> ClientAwareModel:
        return ClientAwareModel({"related": "data"}, self._client_ref)

    @cached_property
    def related_list(self) -> list[ClientAwareModel]:
        return [ClientAwareModel({"item": "data"}, self._client_ref)]

    @cached_property
    def plain(self) -> object:
        return object()

    @cached_property
    def clientless(self) -> BaseModel:
        return BaseModel({"clientless": "data"})


class TestNonRecursiveReattachDiscardsCachedModels:
    """A plain reattach drops exactly the caches that hold a client-aware model."""

    def test_only_caches_holding_models_are_rebuilt(self):
        first, second = MockUSASpendingClient(), MockUSASpendingClient()
        model = _CachingModel({}, first)
        before = {
            name: getattr(model, name)
            for name in ("related", "related_list", "plain", "clientless")
        }
        first.close()

        model.reattach(second)

        assert model.related is not before["related"]
        assert model.related._client is second
        assert model.related_list[0] is not before["related_list"][0]
        assert model.related_list[0]._client is second
        assert model.plain is before["plain"]
        assert model.clientless is before["clientless"]
