# Donation Day outreach

Goal: the go/no-go test in `vision/donation-day.md`. At least 5 calls booked,
at least 2 pilot candidates, from about 50 Bay Area nonprofits.

Two segments, two sequences, three emails each:

| Segment | File | Who |
|---|---|---|
| Pickup-fundraising | `pickup-charities.md` | Nonprofits that collect clothing and household goods door to door (e.g. UCP of the Golden Gate's pickup service) |
| Need-based | `need-based.md` | Furniture banks, shelters, refugee resettlement, foster-care closets |

## Fields Clay fills in

| Field | Example |
|---|---|
| `{{first_name}}` | Dana |
| `{{org}}` | United Cerebral Palsy of the Golden Gate |
| `{{city}}` | Hayward |
| `{{personal_line}}` | One specific sentence from their site or mailer, e.g. "I got your donation-day postcard in Hayward last week." |
| `{{need_example}}` | Need-based only: an item they list as needed, e.g. "dressers and dining tables" |

## Rules

- **Honest:** we are researching and building, not selling a finished product.
  No invented numbers, customers or partners.
- **Personal:** the first line must be real and specific to them. If Clay
  can't find one, don't send.
- **Small:** about 20 a day, Tuesday to Thursday mornings.
- **Stop on reply:** never send a follow-up to someone who answered, and stop
  immediately for anyone who asks.
- **Required in every email (CAN-SPAM):** your real name, a postal address,
  and a plain way to opt out. Placeholders are in the signatures.
- **Replies feed the factory:** label replies `donation-day/reply` in Gmail.
  They are copied into `inbox/signals/` and scored by the signal station.

## Sending setup (new address)

1. Use a separate domain for outreach (e.g. a `getdonationday`-style domain),
   on Google Workspace, so your main address is never at risk.
2. Set SPF, DKIM and DMARC for that domain before the first send.
3. Warm it up: send normal email from it for about two weeks first, then start
   at 10 a day and rise to 20.
4. Connect that inbox as the Gmail connector in Claude, so drafts, sends and
   reply checks happen from the new address.
