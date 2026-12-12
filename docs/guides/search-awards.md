# Search awards

Award search returns one model per prime award. Start with
`client.awards.search()`, choose one award-type category, add filters, and only
then execute the query.

## Build a focused query

```python
from usaspending import USASpendingClient

with USASpendingClient() as client:
    query = (
        client.awards.search()
        .contracts()
        .agency("National Aeronautics and Space Administration")
        .recipient_search_text("California Institute of Technology")
        .time_period("2023-10-01", "2024-09-30")
        .order_by("Award Amount", "desc")
        .limit(20)
    )

    for award in query:
        print(award.award_identifier, award.description)
```

Use `.fiscal_year(2024)` instead of `.time_period(...)` when federal fiscal-year
boundaries are what you mean.

`.recipient_search_text(...)` matches the recipient's registered name, not a
colloquial one. Jet Propulsion Laboratory awards, for example, are reported
under California Institute of Technology.

## Awarding agency or funding agency

`.agency(name)` filters on the **awarding** top-tier agency by default, which
matches the agency view on USAspending.gov. The awarding agency administers the
award; the funding agency supplies the money, and the two differ whenever one
agency pays for work another agency contracts. Choosing the wrong side quietly
changes the totals rather than raising an error, so state which one your
analysis means:

```python
awarding = client.awards.search().contracts().agency(
    "National Aeronautics and Space Administration"
)
funding = client.awards.search().contracts().agency(
    "National Aeronautics and Space Administration", agency_type="funding"
)
```

Awarding-side totals include interagency reimbursable work: contracts another
agency funds but this agency administers. Funding-side totals include work this
agency pays for but another agency administers.

Pass `tier="subtier"` for a sub-agency or office. Use `.agencies(...)` with one
dictionary per agency to filter on several at once:

```python
query = client.awards.search().contracts().agencies(
    {"name": "National Aeronautics and Space Administration",
     "type": "awarding", "tier": "toptier"},
)
```

## Award-type filters

Convenience methods select the corresponding USAspending award-type codes:

- `.contracts()`
- `.grants()`
- `.loans()`
- `.direct_payments()`
- `.idvs()`
- `.other_assistance()`

Award search accepts only one category at a time because the upstream endpoint
offers different fields for different categories. Use
`.award_type_codes(...)` when exact subtypes matter.

Assistance awards use two code series. Starting in FY2026, agencies moved
grant and other assistance reporting from the two-digit codes (`02` through
`11`) to the F-codes (`F001` through `F010`). The convenience methods include
both series. If you list codes by hand, include the F-codes too. For example,
project grants and cooperative agreements are
`.award_type_codes("04", "05", "F001", "F002")`. Without the F-codes, any
series that crosses FY2026 shows a false decline.

## Count before fetching

```python
with USASpendingClient() as client:
    query = (
        client.awards.search()
        .grants()
        .agency("National Aeronautics and Space Administration")
        .keywords("asteroid")
        .fiscal_year(2024)
    )

    total = query.count()
    first = query.order_by("Award Amount", "desc").first()
```

`count()` and `.first()` are separate API operations. A configured `.limit()`
also bounds `count()` and `len(query)`, so those values agree with the number of
rows the bounded query can produce.

## Geographic filters

`.place_of_performance_locations(...)` and `.recipient_locations(...)` take one
dictionary per location. A congressional district is the bare district number,
such as `"01"`, alongside its state, not a combined `"WA-01"` string:

```python
with USASpendingClient() as client:
    district = (
        client.awards.search()
        .contracts()
        .agency("National Aeronautics and Space Administration")
        .place_of_performance_locations(
            {"country_code": "USA", "state_code": "WA", "district_current": "01"}
        )
        .fiscal_year(2024)
        .limit(10)
    )
```

Filtering by `district_current` selects awards under current boundaries.
The locations in the search response still carry the originally reported
districts. Read the explicit properties to compare the two assignments.

```python
with USASpendingClient() as client:
    award = client.awards.search().contracts().award_ids("W91QF018P0056").first()
    if award:
        recipient = award.recipient
        for location in (award.place_of_performance, recipient.location if recipient else None):
            if location:
                print(location.district_original, location.district_current)
```

For this contract, both locations reported `CA-27` in search and `CA-28` in
detail when checked in December 2026. Use `congressional_code_original` and
`congressional_code_current` for just the codes, such as `"27"` and `"28"`.
Missing codes return `None`. Reading a current district can load one detail
response per award, shared by both locations. See
[district loading](related-data.md#congressional-districts) for direct lookups.

Use `.place_of_performance_scope("domestic")` or `("foreign")` when the
question is domestic versus overseas work rather than a specific place. Foreign
performance has no state or district, so scope is the only way to select it.

## Account and classification filters

The search builder also supports award amounts, NAICS and PSC codes,
assistance listings, Treasury Account Symbols, object classes, program
activities, and Disaster Emergency Fund Codes. Treasury Account components take
a dictionary of the parts you want to match, so a single main account can be
isolated within an agency:

```python
with USASpendingClient() as client:
    science = (
        client.awards.search()
        .contracts()
        .agency("National Aeronautics and Space Administration")
        .treasury_account_components({"aid": "080", "main": "0120"})
        .fiscal_year(2024)
        .limit(10)
    )
```

DEF codes are reference data and can change as legislation is enacted. Discover
the API's current codes instead of maintaining a local list:

```python
with USASpendingClient() as client:
    def_codes = client.references.def_codes()
    for def_code in def_codes:
        print(def_code.code, def_code.title)
```

Pass the selected values to `.def_codes(...)`; constructing that search filter
does not perform another reference lookup.

## Subaward summaries by prime award

`client.awards.subaward_summary()` returns one `SubAwardSummary` per matching
prime award, including awards with no subawards. Award-type filters are optional
and may combine categories, such as `.contracts().grants()`.

```python
with USASpendingClient() as client:
    summaries = (
        client.awards.subaward_summary()
        .grants()
        .agency("National Aeronautics and Space Administration")
        .fiscal_year(2024)
        .order_by("subaward_count")
        .limit(5)
    )
    for row in summaries:
        print(row.award_id, row.subaward_count, row.subaward_obligation)
```

Recipient, location, agency, and date filters select **prime awards**. The
reported count and obligations cover each whole award; date filters do not
recalculate totals for subawards in that period. For individual subaward rows,
use `client.subawards.search()` instead. `program_activities()` raises
`ValidationError` here because the grouped endpoint silently ignores it;
accepting it could broaden results or make counts disagree with rows.

Each summary exposes `award_id` (display ID), `award_generated_internal_id`,
`subaward_count`, `subaward_obligation`, `award_obligation`, and
`subaward_to_award_ratio`. Identifiers may be null; the API reports numeric
zeros for absent amounts. For loans, `award_obligation` is subsidy cost. The
server supplies a zero ratio for a zero or missing denominator; other ratios
can exceed one. The wrapper preserves the reported ratio as a `Decimal`
without money rounding or recalculation.

Use `.award_id(generated_id)` for one exact generated prime-award identifier;
the inherited `.award_ids(...)` filter searches display IDs. Default ordering
uses `award_generated_internal_id` descending to avoid ambiguous display IDs.
Supported sort fields are `award_id`, `award_generated_internal_id`,
`subaward_count`, `subaward_obligation`, and `subaward_to_award_ratio`.

Counting uses one award-count request rather than walking summary pages, so
it can report more than 50,000 matches. Counts still honor `.limit()` and
`.max_pages()`; the configured default result limit applies only to iteration.
Row retrieval is subject to the upstream **50,000-row window**, and deep-page
errors propagate; narrow the filters before iterating a large search. Pages contain at most 100
rows. A full final page may require one additional empty-page request because
the API's continuation metadata is unreliable.

Consult the [query reference](../reference/queries.md) for exact signatures and
the [upstream mapping](../usaspending-api/endpoint-mapping.md) for API context.

!!! warning "Large result sets"

    The default result limit protects callers from accidentally fetching very
    large searches. Narrow the query or use the
    [bulk download workflow](spending-and-downloads.md) when you need a full
    extract.
