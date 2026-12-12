# Navigate related data

Models make common USAspending relationships available as properties or query
builders.

## Award relationships

```python
from usaspending import USASpendingClient

with USASpendingClient() as client:
    award = client.awards.find_by_award_id("80GSFC18C0008")

    print(award.recipient.name)
    print(award.recipient.location.formatted_address)
    print(award.awarding_agency.name)
    print(award.funding_agency.name)
    print(award.place_of_performance.state_code)

    recent_transactions = award.transactions.order_by("action_date", "desc").limit(5)
    for transaction in recent_transactions:
        print(transaction.action_date, transaction.transaction_amount)
```

Relationships may use data already embedded in the award response or may issue
another request. Access them while the client remains open.

Funding relationships distinguish internal agency IDs from Treasury codes and
account parents. Resolving an agency code or an unknown account parent can make
an additional lookup; creating the relationship and reading an existing name
does not. Missing mappings remain unresolved instead of guessing an identifier.
Repeated funding relationship reads reuse the same models.

Award searches and `find_by_award_id()` return search rows. Reading a value the
search row supplies, such as a contract's PIID, uses local data. A search row is
a partial view of the award, so a field it omits or reports as null loads award
detail on first read. The award loads once. Call `fetch_all_details()` to choose
when that happens. A direct `find_by_generated_id()` lookup already has the detail
payload. A failed load leaves the projected values available for a later retry.
The period and place of performance built from a search row read a field the
row lacks, such as `potential_end_date` or an address line, from the award
detail, sharing the award's single load. A null `Recipient UEI` in a search row
also loads the award detail, since the UEI is recorded on the award.

A recipient or agency built from another response (an award, a search row, a
spending row, or a parent link) keeps the values that response reported,
including nulls: the source reports them for its own scope, such as the
recipient as named on the award. A field the response lacks, such as an
agency's `abbreviation`, loads from the recipient's or agency's own record,
which reports recipient totals for the latest year and agency fields for the
current fiscal year. Records fetched directly with
`recipients.find_by_recipient_id()` or `agencies.find_by_toptier_code()` are
complete and make no further request for their own fields, so a `year=` lookup
is never replaced by a default one. The `parent` and `parents` of a recipient
fetched with `year=` load their own totals for that same year.

An `Agency` is a toptier agency, and its `agency_id` is the ID that
`agencies.find_by_toptier_code()` reports, however the Agency was built. An
award search row reports that ID with the awarding agency, so reading it makes
no request. The award detail's `awarding_agency.id` and `funding_agency.id`, and
the agency IDs in funding, account and IDV child rows, identify the award's
subtier agency instead. Those differ from the toptier ID whenever the subtier is
not the toptier agency itself: an award by the National Institutes of Health
reports the institutes' ID, not that of the Department of Health and Human
Services. Read the award detail's value as
`award.awarding_subtier_agency.agency_id`; an Agency built from those responses
loads its own `agency_id` from the agency record on first read. An IDV child row
names no toptier code, so its Agency reports `None` until the child award's
detail loads.

Detail values take precedence over search values for the same field, including
zero and explicit null. A fresh read of an embedded relationship uses the new
payload. A relationship saved before loading keeps its values, filling only
the fields it lacked. A loan's
`award_amount` is its face value; `total_obligation` measures its obligation.
An agency's `has_agency_page` is `None` when page availability is unknown.

## Congressional districts

Both `award.place_of_performance` and `award.recipient.location` expose
`district_original` and `district_current`. Each combines the state and
district code from the same response. Without a state you get the code alone.
Without a code you get `None`, even if the other assignment is available.
The unqualified `district` and `congressional_code` reflect the source that
created that location. A saved search location keeps its original district
when an address loads, while a fresh location built from detail reports the
current district.

| Starting point | Original district | Current district |
|---|---|---|
| Award search or `find_by_award_id()` | Local | Loads award detail once |
| `find_by_generated_id()` | Searches for the award on first access | Local |
| Global transaction or subaward search | Local | Unavailable |

A direct lookup is complete for fields in the detail response. To recover
the original districts, the client searches by award type and display ID
and checks the full generated ID across pages. Both locations share the
result. An exhausted search without a match returns `None`. If
`default_result_limit` stops the search before a match or exhaustion, the
client raises `APIError`. Failed requests can be retried.

`fetch_all_details()` loads only the detail response. For offline use, read
an original district on a directly retrieved award before closing the client.
Each award in a loop can require its own search or detail request.

The standalone recipient profile does not identify the district boundaries.
Its unqualified properties remain available, and both explicit versions
return `None`. An award recipient's location stays tied to that award even
after reading recipient profile totals.

## Avoid accidental N+1 requests

Reading a lazy property for every row can turn one search into many detail
requests:

```python
with USASpendingClient() as client:
    awards = client.awards.search().contracts().fiscal_year(2024).limit(100)

    for award in awards:
        print(award.recipient.location.formatted_address)
```

When processing many awards:

- prefer properties already projected by the search endpoint;
- keep result limits explicit;
- enable caching for repeated lookups;
- use bulk downloads when the task requires comprehensive record-level data.

## Detached models

After the client closes, values already supplied by a search row or award detail
remain readable, including embedded recipient, agency, location, and period
values on first access. Reading anything that still needs a request raises
`DetachedInstanceError`: a field a search row omitted or reported as null before
detail loaded, a recipient or agency field the award did not supply, or a
relationship that needs its own API request.
Formatting an award, recipient, or agency with `repr()` uses local fields only.

Reattach the model when later network access is intentional:

```python
with USASpendingClient() as new_client:
    award.reattach(new_client, recursive=True)
    print(award.subawards.count())
```

`recursive=True` also rebinds related models already loaded from the award.
For every model (awards, recipients, subawards, agencies, funding records and
accounts), ordinary reattachment clears cached related models, such as
`recipient.parent` or `subaward.parent_award`, so they are rebuilt with the new
client; recursive reattachment rebinds them in place. A related model you
already hold in a variable keeps its old client unless you use `recursive=True`.
