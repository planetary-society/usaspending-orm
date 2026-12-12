from __future__ import annotations

from collections.abc import Callable
from typing import Any

from titlecase import titlecase

from ..utils.textcase import titlecase_name
from .base_model import PartialModel, _Fill


class Location(PartialModel):
    """Location model for USASpending data.

    A place of performance built from an award search result lacks the address
    lines and foreign fields; it reads those from the award detail.
    """

    _reported: Location | None = None
    _resolve_district: Callable[[bool], dict[str, Any] | None] | None = None

    @classmethod
    def _from_report(
        cls,
        data: dict[str, Any],
        resolve_district: Callable[[bool], dict[str, Any] | None] | None = None,
        fill: _Fill | None = None,
    ) -> Location:
        """Bind an award location, or an original-only transaction/subaward search row.

        Args:
            data: The location payload as its source reported it.
            resolve_district: Returns the award's current (True) or original
                (False) location payload. None for a source that reports the
                original district only.
            fill: Returns the complete payload. None when ``data`` is complete.

        Returns:
            Location: A location that keeps its reported district.
        """
        location = cls(data, fill)
        # PartialModel may replace its data with a merged address. Keep the
        # reported district in a view that never fills, independent of that
        # merge and of recipient profiles.
        location._reported = cls(data)
        # TODO: An award-bound location cannot be pickled, because the resolver
        # is a partial bound to the owning Award, whose client weakref is not
        # picklable. Decide what a detached Location reports for its districts
        # (for example snapshot both payloads in __getstate__ and drop the
        # resolver; dropping it alone would relabel a detail-built location's
        # current district as original), then add a pickle round-trip test.
        location._resolve_district = resolve_district
        return location

    def _district_pair(self, *, current: bool) -> tuple[str | None, str | None]:
        """Read state and district together from one version of the location.

        Args:
            current: True for current boundaries, False for the original report.

        Returns:
            tuple[Optional[str], Optional[str]]: The state code and district
            code, each None when that version does not report it.
        """
        if self._resolve_district is not None:
            data = self._resolve_district(current)
        else:
            data = None if current or self._reported is None else self._reported.raw
        if not data:
            return None, None
        return data.get("state_code"), data.get("congressional_code")

    @staticmethod
    def _format_district(state: str | None, code: str | None) -> str | None:
        """Join a state and district code.

        Args:
            state: The state code, if reported.
            code: The district code, if reported.

        Returns:
            Optional[str]: 'State-District', the bare code without a state, or
            None without a code.
        """
        if not code:
            return None
        return f"{state}-{code}" if state else code

    # simple direct fields --------------------------------------------------
    @property
    def address_line1(self) -> str | None:
        """First line of the address.

        Returns:
            Optional[str]: Address line 1 in title case, or None.
        """
        return self._format_location_string_property(self.get_value(["address_line1"]))

    @property
    def address_line2(self) -> str | None:
        """Second line of the address.

        Returns:
            Optional[str]: Address line 2 in title case, or None.
        """
        return self._format_location_string_property(self.get_value(["address_line2"]))

    @property
    def address_line3(self) -> str | None:
        """Third line of the address.

        Returns:
            Optional[str]: Address line 3 in title case, or None.
        """
        return self._format_location_string_property(self.get_value(["address_line3"]))

    @property
    def city_name(self) -> str | None:
        """Name of the city.

        Returns:
            Optional[str]: City name in title case, or None.
        """
        city_name = self.get_value(["city_name", "city"])
        if not isinstance(city_name, str):
            return None
        return titlecase(city_name)

    @property
    def city(self) -> str | None:
        """Alias for city_name.

        Returns:
            Optional[str]: City name in title case, or None.
        """
        return self.city_name

    @property
    def state_name(self) -> str | None:
        """Full name of the state.

        Returns:
            Optional[str]: State name in title case, or None.
        """
        state_name = self.get_value(["state_name", "state"])
        if not isinstance(state_name, str):
            return None
        return titlecase(state_name)

    @property
    def country_name(self) -> str | None:
        """Name of the country.

        Returns:
            Optional[str]: Country name (USA is normalized to 'USA'), or None.
        """
        country = self._format_location_string_property(self.get_value(["country_name"]))
        if country and country.lower() == "usa":
            country = "USA"
        return country

    @property
    def zip4(self) -> str | None:
        """ZIP+4 postal code.

        Returns:
            Optional[str]: The ZIP+4 code, or None.
        """
        return self.get_value(["zip4"])

    @property
    def county_name(self) -> str | None:
        """Name of the county.

        Returns:
            Optional[str]: County name in title case, or None.
        """
        county_name = self.get_value(["county_name", "county"])
        if not isinstance(county_name, str):
            return None
        return titlecase(county_name)

    @property
    def county_code(self) -> str | None:
        """County code.

        Returns:
            Optional[str]: The county code, or None.
        """
        return self.get_value(["county_code"])

    @property
    def congressional_code(self) -> str | None:
        """District as reported by this location's source (search original or award detail current).

        Returns:
            Optional[str]: The congressional district code, or None.
        """
        if self._reported is not None:
            return self._reported.congressional_code
        return self.get_value(["congressional_code", "district"])

    @property
    def congressional_code_original(self) -> str | None:
        """Originally reported district code. A direct award lookup may search for it.

        Returns:
            Optional[str]: The original district code, or None when unavailable.
        """
        return self._district_pair(current=False)[1]

    @property
    def congressional_code_current(self) -> str | None:
        """District code under current boundaries, loaded from award detail if needed.

        Returns:
            Optional[str]: The current district code, or None when unavailable.
        """
        return self._district_pair(current=True)[1]

    @property
    def district_original(self) -> str | None:
        """Original district with its reported state.

        Returns:
            Optional[str]: String formatted as 'State-District' (e.g., 'CA-27'),
            the bare code without a state, or None if the code is unavailable.
        """
        return self._format_district(*self._district_pair(current=False))

    @property
    def district_current(self) -> str | None:
        """Current district with its reported state.

        Returns:
            Optional[str]: String formatted as 'State-District' (e.g., 'CA-28'),
            the bare code without a state, or None if the code is unavailable.
        """
        return self._format_district(*self._district_pair(current=True))

    @property
    def foreign_province(self) -> str | None:
        """Province name for foreign locations.

        Returns:
            Optional[str]: The foreign province name, or None.
        """
        return self.get_value(["foreign_province"])

    @property
    def foreign_postal_code(self) -> str | None:
        """Postal code for foreign locations.

        Returns:
            Optional[str]: The foreign postal code, or None.
        """
        return self.get_value(["foreign_postal_code"])

    # dual-source fields ----------------------------------------------------
    @property
    def state_code(self) -> str | None:
        """Two-letter state abbreviation.

        Returns:
            Optional[str]: The state code (e.g., 'CA', 'NY'), or None.
        """
        return self.get_value(["state_code", "Place of Performance State Code"])

    @property
    def country_code(self) -> str | None:
        """Country code.

        Returns:
            Optional[str]: The country code (e.g., 'USA', 'GBR'), or None.
        """
        return self.get_value(["location_country_code", "Place of Performance Country Code"])

    @property
    def zip5(self) -> str | None:
        """5-digit ZIP code.

        Returns:
            Optional[str]: The 5-digit ZIP code, or None when the record has none.
        """
        val = self.get_value(["zip5", "Place of Performance Zip5"])
        return str(val) if val is not None else None

    # convenience -----------------------------------------------------------
    @property
    def district(self) -> str | None:
        """Formatted district as reported by this location's source.

        Returns:
            Optional[str]: String formatted as 'State-District' (e.g., 'CA-12'),
            or None when the record has neither part.
        """
        if self._reported is not None:
            return self._reported.district
        state = self.state_code
        return self._format_district(state, self.congressional_code) or state or None

    @property
    def formatted_address(self) -> str | None:
        """Full address formatted as a multi-line string.

        Returns:
            Optional[str]: Formatted address string, or None if no address components exist.
        """
        lines: list[str] = [
            line for line in (self.address_line1, self.address_line2, self.address_line3) if line
        ]
        trailing = [p for p in (self.city, self.state_code, self.zip5) if p]
        if trailing:
            lines.append(", ".join(trailing))
        if self.country_name:
            lines.append(self.country_name)
        return "\n".join(lines) or None

    def _format_location_string_property(self, text: str) -> str | None:
        """Format a location string with string check.

        Args:
            text: Input text to format.

        Returns:
            Optional[str]: Title-cased string or None if input is not a string.
        """
        if not isinstance(text, str):
            return None
        return titlecase_name(text.strip())

    def __repr__(self) -> str:
        """String representation of Location.

        Returns:
            str: String containing city, state code, and country code.
        """
        local = self._local()
        return f"<Location {local.city or '?'} {local.state_code or ''} {local.country_code or ''}>"
