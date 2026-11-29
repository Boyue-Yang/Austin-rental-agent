# Review Annotation Guideline (v1.2)

This guideline defines how to label apartment reviews for the Austin Housing Agent.
The same rules are used for human annotation, for the LLM labeling prompt, and for evaluating
the DeBERTa classifier, so **follow the rules even when you would personally judge a case differently**.
If a rule seems wrong, write it in the `notes` column and raise it at the checkpoint, instead of silently deviating.

## 1. What you label

Each review gets:

1. **One review type** (required): `lived_experience`, `prospective`, `staff_shoutout` or `generic`.
2. **14 topics**, each one of:
   - *empty*: the topic is not mentioned, or mentioned without any judgment;
   - `pos`: the review praises this aspect;
   - `neg`: the review complains about this aspect.

The sheet shows the star rating and the property name as context. Use them only to read the tone correctly
(e.g. sarcasm, or a short review whose meaning is unclear). **Every label must be supported by the text**:
a 1★ rating alone does not make any topic `neg`, and a 5★ "Great!" is still `generic` with no topics.

## 2. Workflow

1. Open `data/processed/gold/gold_v1_annotation.xlsx`, sheet `reviews`.
   Every label cell has a dropdown; do not type values by hand. Hover over a topic header to see a short definition.
   The `labels` sheet is a one-page summary of this guideline.
2. Read the whole review once, choose `review_type`, then go through the topic columns.
   Most reviews mention 0-3 topics; leave the rest empty.
3. **Checkpoint: stop after the first 50 rows (red line).** Run the validator (below), then review these
   50 with the project owner. Revise the guideline where needed, fix the 50 labels, and only then continue.
4. Use `notes` for anything uncertain: a rule that didn't fit, a label you hesitated over, a review that is not in English.
5. When finished, run the validator again and fix every reported problem:

   ```bash
   python -m src.labeling.load_gold --partial   # during annotation
   python -m src.labeling.load_gold             # final: all 500 rows must be labeled
   ```

Pace: roughly 30-60 seconds per review; 500 reviews take about 6-8 hours. Work in sessions of at most an hour.
Don't look up the property online or read its other reviews while labeling.

## 3. Review type (choose exactly one)

Decide in this order; the first rule that applies wins.

| Step | Question | Type |
|---|---|---|
| 1 | Does the author describe **anything concrete about living there**: the unit, the building, repairs, neighbors, noise, fees, safety, amenities they used, how management handled a problem? Former residents and renewals count. | `lived_experience` |
| 2 | Has the author only **toured, applied, signed, or is waiting to move in**, and describes that process or what they saw? | `prospective` |
| 3 | Is the review **only about staff members** (praise or complaint), with no concrete event or other aspect, **and the author does not say they live or lived there**? | `staff_shoutout` |
| 4 | Otherwise: vague overall judgment with no concrete content. | `generic` |

**Short reviews (v1.2).** A short review that clearly judges one of the 14 topics counts as `lived_experience` for step 1, even if it does not say the author lived there ("Nice place, great area." → `lived_experience`, `location = pos`). Only reviews whose judgment points at no topic ("Very good", "Nice place") are `generic`. This does not change steps 2 and 3: a short review only about staff is still `staff_shoutout`.

**Residents who only talk about staff (v1.2).** If the author clearly says they live or lived there ("I love living here", "I've lived here 4 years", "renewed 4 times", "been here since 2019") and the review is only about staff, label it `lived_experience` with `staff_management` set. These reviews come from real residents, so they should count in the property's staff statistics. Use `staff_shoutout` only when nothing says the author lives there ("Grace was very helpful", "Terrible management staff"). A single "us" or "the residents" is not enough on its own, but context that clearly shows they lived there counts ("he is always hiding from me … last manager was way better" — they lived through two managers).

**Visitors and short stays (v1.2).** Visitors, delivery drivers, Airbnb or hotel-style guests who describe concrete conditions of the property are labeled like residents (`lived_experience`). No extra field.

Examples:

| Review | Type | Why |
|---|---|---|
| "Great place to live!" | `generic` | No concrete content |
| "Worst apartment ever. Avoid at all costs." | `generic` | Strong, but nothing concrete |
| "Jessica is the best! Thank you for everything!" | `staff_shoutout` | Only about a person |
| "Management is rude and useless." | `staff_shoutout` | Only about staff, no concrete event |
| "Thanks Sarah for the great tour!" | `staff_shoutout` | The tour is only the occasion for praising a person |
| "Toured today, units are spacious and it's close to campus. Sarah was super helpful." | `prospective` | Describes what they saw on the tour |
| "Just signed my lease, the process was quick and easy!" | `prospective` | Only the leasing process |
| "Carlos fixed my AC the same day I submitted the request." | `lived_experience` | A concrete repair event, even though it praises a person |
| "Lived here 2 years. Quiet, but the elevators break constantly." | `lived_experience` | Concrete living experience |
| "Just moved in, so far so good!" | `generic` | Has moved in but says nothing concrete |
| "They offered a gift card for 5-star reviews. Don't trust them." | `generic` | Only about the reviews themselves |

## 4. Topics

For each topic: what belongs there, what goes elsewhere, and typical `pos` / `neg` signals.

### `maintenance_repairs` (repair service)
The repair **service** only: whether repair and service requests get answered (including pest-control requests: "roaches reported, never handled" → `pests_mold = neg` and `maintenance_repairs = neg`), how fast, whether the fix holds, how reliable the maintenance staff's work is, unannounced entry for maintenance.
- `pos`: "Maintenance is quick", "my dishwasher was fixed the next day", "they come within 1-2 days".
- `neg`: "submitted 5 requests, nobody came", "AC out for 2 weeks and they did nothing", "they patched it and it leaked again".
- Whether the thing itself works or keeps breaking is `unit_facilities`. Label maintenance only when the review says how the repair went. "Our AC sometimes stops working, but maintenance comes within 1-2 days" → `unit_facilities = neg`, `maintenance_repairs = pos`.
- Maintenance staff: judging only the work or the service ("maintenance is incredible", "poor maintenance") → here only. Judging the people themselves (a named person, or words like awesome, exceptional, nice, friendly, helpful about them) → `staff_management`. When a review does both ("Eduardo the maintenance is awesome, he takes care of my requests fast") → label **both**, same direction. A vague word with no work content ("Eduardo is awesome") → `staff_management` only.
- "Well maintained / well kept" with no repair or request mentioned is about condition → `unit_building`.
- Elevators, doors, gates, key fobs → `elevators_access`; add maintenance only when the review talks about the repair (see `elevators_access`). Mold and pests → `pests_mold`.

### `unit_facilities` (in-unit facilities, v1.2 new)
Whether the equipment inside the unit works and how good it is: appliances (fridge, dishwasher, oven/stove, microwave, in-unit washer/dryer, disposal), AC and heating, water (leaks, water pressure, hot water, water shut-offs), plumbing and toilets, electricity, internet/cable, cabinets, closets, windows, blinds, ceiling fans, furniture that breaks.
- `pos`: "updated appliances", "in-unit washer and dryer", "the AC works great". `neg`: "our AC sometimes stops working", "broken fridge and dishwasher", "internet is horrible", "water shut off for days".
- Something that keeps breaking → `neg` here. Add `maintenance_repairs` only if the review says how the repair went (fast → `pos`; ignored, slow, or not holding → `neg`).
- Damage done by other people (windows smashed by vandals, doors broken in a break-in) → `safety_security`, not here (G0071).
- Shared facilities (pool, gym, shared laundry room, study rooms) → `amenities`. Roof leaks, collapsing ceilings, cracked walls, wonky floors (the structure) → `unit_building`.

### `elevators_access`
Anything that affects getting into the building, your unit or the garage: elevators, key fobs, door locks (including balcony doors that don't lock), building and stairwell doors, building entry, garage gates and garage doors. Interior cabinet or closet doors are `unit_facilities`. If a review only says "doors", assume access doors.
- `neg`: "elevators down for weeks", "fob stopped working", "garage gate broken again".
- An elevator / door / gate that is just broken ("many doors are broken") → here. Garage gates and garage doors also count for `parking` (same direction).
- If the review also says how the repair went, label **both** here and `maintenance_repairs` with the same direction: fixed quickly ("helped me with a gate issue promptly over the weekend" → both `pos`), or left unfixed for a long time / requests ignored ("elevator down 160 days", "locks haven't worked in months" → both `neg`).

### `pests_mold`
Roaches, rats, mice, bed bugs, ants, mold, mildew, persistent bad smells in the unit.
- `pos` is rare ("never had a bug problem"). `neg`: "roaches everywhere", "black mold in the vents".

### `noise`
Noisy neighbors, thin walls, construction, parties, fire alarms going off at night.
- Thin walls → `noise = neg` and also `unit_building = neg` (build quality).
- `pos`: "very quiet". `neg`: "can hear everything through the walls", "fire alarm at 3am every week".

### `cleanliness`
Cleanliness of hallways, common areas (including a dirty pool or dog park, also `amenities`), trash rooms and chutes, dog waste; condition of the unit at move-in (dirty, stained).
- `neg`: "hallways smell like trash", "unit was filthy when I moved in". `pos`: "common areas are always spotless".

### `safety_security`
Crime, car break-ins, theft, stolen packages, homeless people in the building, security guards and cameras, feeling safe.
- `pos`: "feel very safe here". `neg`: "car broken into twice", "packages stolen constantly".

### `parking`
Parking availability, garage, towing, guest parking, parking cost.
- `neg`: "towed from my own spot", "never enough guest parking".
- A parking **fee** complaint can be both `parking` and `fees_deposit`.
- Parking lot and driveway surface (potholes, speed bumps) → here. Broken garage gates or doors → `elevators_access` and also here.

### `staff_management`
Staff and management attitude, communication, responsiveness, accountability, front desk, leasing office behavior, corporate.
- Corporate / the management company counts here too: "office staff are nice but bound by corporate policy" → praise + complaint → `neg` (G0076).
- `pos`: "staff are friendly and helpful". `neg`: "never answer emails", "rude front desk", "management doesn't care".
- A `staff_shoutout` review **must** have `staff_management` set.
- Maintenance staff: see `maintenance_repairs`. Judging their work → `maintenance_repairs`; judging the people (named, or awesome / nice / friendly about them) → also here.

### `leasing_process`
Tours, applications, lease signing, renewals, move-in day logistics, unit not ready on move-in date, guarantor requirements, and the move-out procedure (notice, inspection, how the final payment is handled).
- Lease enforcement is also here: default / late notices, lease violations, early termination and lease-break terms, eviction. The money side of the same event (the amount owed, late fees) → also `fees_deposit`. Anything at the move-out stage (deposit return, move-out charges, final statements, collections after moving out) → `leasing_process` **and** `fees_deposit` (G0015, G0054, G0056). A billing mistake during the stay ("charged the same deposit twice" two years in, a wrong past-due balance) → `fees_deposit` only (G0032, G0033). Early termination or denied renewals ("the only solution is to move out and break the contract") → `leasing_process` (G0065).
- A judged tour ("great tour", "rushed the tour") counts here, and also under `staff_management` when the agent is judged.
- The steps before moving in, at renewal and at move-out: is the process smooth? Money problems during the stay (double-charged deposit, billing errors) → `fees_deposit` only. If the problem happened at the signing / renewal step itself ("they never told me about this fee when I signed", "lease terms changed at renewal"), label both.
- `pos`: "application process was smooth". `neg`: "move-in date delayed three times", "lease terms changed after signing".

### `fees_deposit`
Rent level and value for money, extra or hidden fees, utility bills, late fees, rent increases, security deposit, move-out charges.
- Value-for-money statements count: "you pay a lot for very little", "far below what I'm paying for" → `neg`; "for the price I paid, I was very happy", "affordable for the space" → `pos`.
- `pos`: "affordable for the area", "got my full deposit back". `neg`: "$200/month in hidden fees", "charged $900 for carpet cleaning".
- A neutral fact ("rent is $1,400") is not a judgment: leave empty.
- Price mentioned only to back up a demand about something else ("It's expensive to live here. Get more security guards") → empty (G0026).

### `amenities`
Shared facilities and services: pool, gym, study rooms, rooftop, events, coffee, dog park, package lockers as a facility.
- `pos`: "the rooftop pool is amazing". `neg`: "pool closed all summer", "gym equipment always broken".
- Mailboxes, package holding, valet trash and similar building services also go here.
- Deliveries: how the property receives and keeps packages (package room, lockers, office holding packages, lost packages) → here. Couriers or visitors who can't get into the property (locked gate, broken call box) → `elevators_access`. Packages stolen → `safety_security`.

### `unit_building`
The fixed traits of the unit and building: size, layout, natural light, views, finishes (counters, floors) and furniture style or quality, structure (roof, ceilings, walls), renovation, age and build quality, overall condition ("well maintained", "in great shape"), whether it matches the advertising.
- Age alone is a fact: "older apartments, but I was very satisfied" → empty. Age with a judgment: "old and run-down", "Disrepair, musty, and poor quality", "you get what you pay for, barely livable" → `neg` (but a concession like "older, you get what you pay for, but I had no major issues" follows the conclusion → `pos`, G0062); "newly renovated" → `pos`. ("Updated appliances" → `unit_facilities = pos`.)
- Words about how the place looks ("beautiful", "gorgeous": "the apartment looks beautiful", "overall it's a beautiful place to live") → `pos` (G0028, G0041). Vague words ("nice / great / good place") point at no topic: leave empty.
- `pos`: "spacious units with great views". `neg`: "cheap construction, falling apart", "nothing like the photos".

### `location`
Location, neighborhood, walkability, distance to campus / downtown / stores.
- Location is about where the property sits and what is around it. How you get *in* (which gate or entrance is open, locked gates, the address leading to a closed entrance) is `elevators_access`, not location (G0022). "Hard to find" with no entrance problem → here.
- `pos`: "5 minutes walk to campus". `neg`: "nothing within walking distance".

## 5. General rules

1. **Judgment, not mention.** Label a topic only when the text praises or complains about it.
   "I asked about parking" or "rent is $1,400" → empty. Neutral words ("fine", "okay", "not bad") are not a judgment: in "Units look fine, but the walls are thin", "look fine" adds nothing; the thin walls give `noise = neg` and `unit_building = neg`.
2. **Both praise and complaint on the same topic → `neg`.** `neg` means "someone complained about this".
   "Maintenance is usually fast but they took three weeks to fix our AC" → `maintenance_repairs = neg` (and `unit_facilities = neg` for the broken AC).
   A mild wish inside clear praise is not a complaint: "Amenities are great, pool and hot tub are amazing, gym could be better" → `amenities = pos` (G0078). A real con ("Cons: our AC sometimes stops working") is a complaint.
   The complaint must be about that topic itself. If it belongs to another topic, label it there and keep this topic as praised: "The office staff is GREAT but management needs more security" → `staff_management = pos`, `safety_security = neg`.
   Concession: when the author grants a downside and then dismisses it ("Traffic can suck, that is true, but it's extremely central"), follow the author's conclusion → `location = pos`.
3. **Different topics are independent.** "Front desk is nice but there's mold" → `staff_management = pos`, `pests_mold = neg`.
   **One sentence can count for several topics.** If, read carefully, a sentence really says something about two topics, label both; you don't have to pick one. Check: would a renter looking at topic B want this review counted there? "Garage gate broken for a month" → `elevators_access` and `parking`. Don't add a topic just because it is related (a gate problem is not automatically `safety_security` unless the review says it made them feel unsafe).
4. **Type constraints** (the validator checks these):
   - `generic` → all topics empty.
   - `staff_shoutout` → only `staff_management` (pos or neg); all other topics empty.
   - `prospective` usually only involves leasing, staff, unit, amenities, location or fees. Living problems
     such as noise or pests mean the author lived there → `lived_experience`.
5. **Only this property.** Ignore comparisons with the author's previous apartment.
6. **The author's claims count.** "There are roaches" → `neg`, even if you can't verify it. Pure hearsay ("I heard there might be roaches") → empty.
7. **Updates in the same review.** If the author updates an earlier complaint ("UPDATE: they finally fixed it"), label the final state
   per topic, but if a problem lasted unreasonably long before being fixed, keep `neg` and note it. A bad staff member who "has since been replaced", with the rest of the staff praised → `staff_management = pos` (G0078).
8. **Sarcasm**: label the intended meaning ("Love waking up to the fire alarm at 3am" → `noise = neg`).
9. **Content outside the 14 topics**: use the nearest topic if it clearly fits, otherwise leave empty. Do not invent topics. "Friendly neighbors" has no topic.
10. **Company pages**: some places are management companies (e.g. "CWS Apartment Homes") whose reviews describe other properties. Label the text normally.
11. **Non-English or unreadable reviews**: set `generic`, leave topics empty, and write "non-English" in `notes`.

## 6. Worked examples

**A.** "I've lived here two years. Maintenance always comes the same day, the gym is great and it's a short walk to campus.
Only downside is parking is a nightmare on weekends."
- `lived_experience`; `maintenance_repairs = pos`, `amenities = pos`, `location = pos`, `parking = neg`

**B.** "Front desk staff are sweet but there is black mold in my bathroom and management ignores my emails."
- `lived_experience`; `staff_management = neg` (praise + complaint on the same topic → neg), `pests_mold = neg`

**C.** "Ximena was amazing during my tour! So helpful and knowledgeable."
- `staff_shoutout`; `staff_management = pos`

**D.** "Elevators broke three times this month and I live on the 18th floor. They charged us a $75 'amenity fee' too."
- `lived_experience`; `elevators_access = neg`, `fees_deposit = neg`

**E.** "Moved out in May and they kept my entire deposit for 'cleaning'. The unit was spotless."
- `lived_experience`; `fees_deposit = neg`, `leasing_process = neg` (move-out stage)

**F.** "Love it here!!!"
- `generic`; no topics

**G.** "Applied in March, they lost my application twice and the move-in date got pushed back a week."
- `prospective` (or `lived_experience` if they describe living there afterwards); `leasing_process = neg`

**H.** "Packages get stolen from the lobby all the time and there are people sleeping in the stairwells."
- `lived_experience`; `safety_security = neg`

## 7. Optional: self-consistency check

With a single annotator there is no second person to compare against. About a week after finishing,
relabel 50 randomly chosen rows in a copy of the sheet without looking at your earlier labels,
and report the agreement (Cohen's kappa per field). This shows how stable the labels are.

## Changelog

- v1 (2026-11-20): initial version; 4 review types, 13 topics with none / pos / neg.
- v1.1 (2026-11-22): the workbook shows the star rating and property name as context; labels still must be supported by the text.
- v1.2 (2026-11-29, confirmed by Fangyuan after the G0001–G0100 review): short reviews with a topic judgment are `lived_experience`; visitors labeled like residents; "well maintained" → `unit_building`; maintenance staff work vs person; neutral words empty; `elevators_access` covers all access doors and garage gates (also `maintenance_repairs` when the repair itself is described); parking lot surface → `parking`; mailboxes/building services → `amenities`; mixed → `neg` only when the complaint is about that topic, concession rule; age rules under `unit_building`; out-of-schema content and company pages. Adds a 14th topic, `unit_facilities` (in-unit equipment); `maintenance_repairs` now covers the repair service only. One sentence may count for several topics. Garage gates count for both `elevators_access` and `parking`. Thin walls count for both `noise` and `unit_building`. Staff-only reviews from authors who say they live there are `lived_experience`, not `staff_shoutout`. Review length (short) is computed from word count, not labeled.
