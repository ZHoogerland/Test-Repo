# Donation Day — vision

_Working name. Status: idea, not yet validated. Owner approves every feature._

## The problem

Two kinds of nonprofits collect household goods, and both waste money doing it.

1. **Need-based nonprofits** (furniture banks, shelters, refugee resettlement)
   give items straight to families. They need *specific* things — a twin bed,
   kids' clothes in size 8 — and often don't have them. Furniture Bank of Metro
   Detroit had 120+ families waiting in Feb 2026, about 40 it could not serve
   for lack of items.
2. **Pickup-fundraising nonprofits** (e.g. United Cerebral Palsy of the Golden
   Gate's household goods pickup) collect donations door to door, often to
   resell by the pound. They find donors with direct mail. At ~$0.40–0.85 a
   postcard and a ~1–5% response rate, mail can cost more per donating
   household than the goods earn. _(Rough estimate — validate.)_

Meanwhile donors want an easy, guilt-free way to give things away, and charities
pay to throw away the junk they shouldn't have collected.

## The product: a digital donation day

- **Donors opt in once** and get a text before each donation day in their area.
  They list what they're putting out (photo optional).
- **Need-based nonprofits claim first:** they see what's on offer nearby and
  claim the specific items their families need.
- **Pickup nonprofits take the rest:** they see the volume and addresses
  before the truck rolls and plan the route.
- **Nobody collects junk:** items no one claims are never picked up, and the
  donor is pointed to Buy Nothing or similar.

The nonprofit always does its own pickup. We are the matching and routing
layer; we never touch a truck.

## Who it's for, in order

1. Pickup-fundraising nonprofits in the East Bay (clear cost to cut: mail).
2. Need-based nonprofits in the same area (claim specific items first).
3. Donors in those neighbourhoods.

## Principles

- **Nonprofit chooses, before anyone drives.** Every feature should reduce
  wasted trips or wasted mail.
- **Donating takes under a minute.** No accounts for donors to start;
  a phone number is enough.
- **Free for donors and need-based nonprofits.**
- **Privacy:** a donor's address is shared only with the nonprofit that
  claimed their items, and only for that pickup.
- **Give back:** at least 1% of revenue goes to the nonprofits that use it
  (Pledge 1% model).

## Not doing (non-goals)

- Trucks, drivers, hauling or scheduling our own pickups.
- Selling items, or a marketplace between people.
- Taking payments from donors (for now).
- Ads, or selling donor data.
- Anything outside household goods and clothing (cars, food, money).

## First slice to build

1. A nonprofit creates a donation day for an area and a date.
2. A donor opts in by phone number, lists items with an optional photo and
   category, and gets a reminder text.
3. A nonprofit sees the list for its day and claims items.
4. The pickup nonprofit gets the claimed-and-unclaimed list as a route-ordered
   pickup sheet.

## How it might make money (hypotheses to test)

| Who pays | For what | Confidence |
|---|---|---|
| Pickup-fundraising nonprofits | Monthly subscription, sold as "cut your mail spend" | medium |
| Cities / counties | Waste diversion (cf. NYC's donateNYC) | low, slow sales |
| Donors | Optional fee for a guaranteed pickup | low |

Expect a modest, self-sustaining business, not a venture-scale one.

## Validation plan (go / no-go before building)

Outbound with Clay to ~50 Bay Area organisations:
pickup-fundraising programs (UCP of the Golden Gate and similar) and
need-based ones (furniture banks, shelters, resettlement agencies).

Ask:
1. How many mailers do you send per donation day, and what does that cost?
2. What share of households respond?
3. Roughly how many pounds per stop, and what are you paid per pound?
4. How do you screen items before pickup today?
5. Would you claim items from a local feed of photos? Would you pay to replace
   mailers?

**Go** if at least 5 organisations agree to a call and at least 2 would pilot.
**No-go** if replies say mail is cheap or pickups aren't the bottleneck.
