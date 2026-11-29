# LLM labels vs gold, dev split (schema v1.2, prompt p3)

Run 2026-11-29. Haiku 5.5 (`claude-haiku-5-5`, effort low) on G0001–G0100; actual cost $0.033 for 100 reviews
(5-review smoke test $0.005 + 95 reviews $0.028), no retries, 0 parse failures. Sonnet 5.5 not run yet.
Targets: review type accuracy ≥ 0.85, mean topic macro F1 ≥ 0.75 (macro F1 of a topic = mean of its pos F1 and neg F1).

Caveat: this is not an unbiased estimate. Guideline v1.2 was revised on these same 100 reviews (several rules
cite dev sample_ids), and that guideline is the prompt. The test split (G0101–G0500) gives the real number.


100 labeled gold reviews (gold_v1_labels.csv).

| system | type acc | type macro F1 | mean topic macro F1 | weighted type acc | weighted topic F1 | violations |
|---|---|---|---|---|---|---|
| haiku | 0.950 | 0.841 | 0.933 | 0.942 | 0.943 | 0.0% |

## haiku

Predictions: `data/processed/predictions/llm_claude-haiku-5-5_dev.csv`; rule violations 0.0%; missing 0

### Unweighted

n = 100; review type accuracy **0.950**, macro F1 0.841; mean topic macro F1 **0.933**

Review type confusion (rows = gold, columns = predicted):

| gold \ pred | lived_experience | prospective | staff_shoutout | generic |
|---|---|---|---|---|
| lived_experience | 81 | 1 | 0 | 2 |
| prospective | 0 | 6 | 0 | 0 |
| staff_shoutout | 0 | 2 | 5 | 0 |
| generic | 0 | 0 | 0 | 3 |

| topic | pos F1 | pos P | pos R | n pos | neg F1 | neg P | neg R | n neg | macro F1 |
|---|---|---|---|---|---|---|---|---|---|
| maintenance_repairs | 0.97 | 0.95 | 1.00 | 18 | 0.91 | 0.89 | 0.94 | 17 | 0.94 |
| unit_facilities | 0.86 | 0.75 | 1.00 | 3 | 0.97 | 0.93 | 1.00 | 14 | 0.91 |
| elevators_access | 1.00 | 1.00 | 1.00 | 1 | 0.96 | 1.00 | 0.92 | 13 | 0.98 |
| pests_mold | 1.00 | 1.00 | 1.00 | 1 | 1.00 | 1.00 | 1.00 | 15 | 1.00 |
| noise | 1.00 | 1.00 | 1.00 | 4 | 1.00 | 1.00 | 1.00 | 8 | 1.00 |
| cleanliness | 1.00 | 1.00 | 1.00 | 5 | 0.88 | 0.85 | 0.92 | 12 | 0.94 |
| safety_security | 1.00 | 1.00 | 1.00 | 3 | 0.97 | 1.00 | 0.94 | 18 | 0.99 |
| parking | 1.00 | 1.00 | 1.00 | 2 | 0.95 | 1.00 | 0.90 | 10 | 0.97 |
| staff_management | 0.98 | 0.98 | 0.98 | 46 | 0.97 | 0.97 | 0.97 | 32 | 0.97 |
| leasing_process | 0.84 | 0.80 | 0.89 | 9 | 0.72 | 0.69 | 0.75 | 12 | 0.78 |
| fees_deposit | 1.00 | 1.00 | 1.00 | 7 | 0.97 | 1.00 | 0.94 | 17 | 0.98 |
| amenities | 0.92 | 0.92 | 0.92 | 12 | 0.86 | 0.90 | 0.82 | 11 | 0.89 |
| unit_building | 0.94 | 0.89 | 1.00 | 16 | 0.85 | 0.79 | 0.92 | 12 | 0.89 |
| location | 0.94 | 0.94 | 0.94 | 18 | 0.67 | 0.50 | 1.00 | 1 | 0.81 |

### Weighted by sampling weight

n = 100; review type accuracy **0.942**, macro F1 0.852; mean topic macro F1 **0.943**

Review type confusion (rows = gold, columns = predicted):

| gold \ pred | lived_experience | prospective | staff_shoutout | generic |
|---|---|---|---|---|
| lived_experience | 7469.0 | 168.8 | 0 | 50.9 |
| prospective | 0 | 642.9 | 0 | 0 |
| staff_shoutout | 0 | 337.7 | 740.5 | 0 |
| generic | 0 | 0 | 0 | 208.2 |

| topic | pos F1 | pos P | pos R | n pos | neg F1 | neg P | neg R | n neg | macro F1 |
|---|---|---|---|---|---|---|---|---|---|
| maintenance_repairs | 0.96 | 0.93 | 1.00 | 18 | 0.92 | 0.88 | 0.97 | 17 | 0.94 |
| unit_facilities | 0.80 | 0.66 | 1.00 | 3 | 0.96 | 0.93 | 1.00 | 14 | 0.88 |
| elevators_access | 1.00 | 1.00 | 1.00 | 1 | 0.98 | 1.00 | 0.96 | 13 | 0.99 |
| pests_mold | 1.00 | 1.00 | 1.00 | 1 | 1.00 | 1.00 | 1.00 | 15 | 1.00 |
| noise | 1.00 | 1.00 | 1.00 | 4 | 1.00 | 1.00 | 1.00 | 8 | 1.00 |
| cleanliness | 1.00 | 1.00 | 1.00 | 5 | 0.89 | 0.87 | 0.91 | 12 | 0.94 |
| safety_security | 1.00 | 1.00 | 1.00 | 3 | 0.99 | 1.00 | 0.98 | 18 | 0.99 |
| parking | 1.00 | 1.00 | 1.00 | 2 | 0.94 | 1.00 | 0.89 | 10 | 0.97 |
| staff_management | 0.99 | 1.00 | 0.99 | 46 | 0.98 | 0.98 | 0.98 | 32 | 0.99 |
| leasing_process | 0.84 | 0.80 | 0.89 | 9 | 0.78 | 0.73 | 0.84 | 12 | 0.81 |
| fees_deposit | 1.00 | 1.00 | 1.00 | 7 | 0.96 | 1.00 | 0.93 | 17 | 0.98 |
| amenities | 0.93 | 0.90 | 0.97 | 12 | 0.91 | 0.94 | 0.88 | 11 | 0.92 |
| unit_building | 0.96 | 0.92 | 1.00 | 16 | 0.80 | 0.70 | 0.92 | 12 | 0.88 |
| location | 0.92 | 0.89 | 0.96 | 18 | 0.87 | 0.77 | 1.00 | 1 | 0.90 |

# Disagreements by pattern

Pattern names: `extra X` = model set X where gold is empty; `missed X` = gold set X, model empty; `X flipped` = opposite polarity. Each line: sample_id, gold -> model, start of the review text.

## haiku: 44 disagreements in 100 reviews

| pattern | count |
|---|---|
| extra leasing_process | 6 |
| extra unit_building | 5 |
| missed leasing_process | 4 |
| extra maintenance_repairs | 3 |
| missed amenities | 3 |
| type lived_experience -> generic | 2 |
| extra location | 2 |
| extra cleanliness | 2 |
| type staff_shoutout -> prospective | 2 |
| extra amenities | 2 |
| extra unit_facilities | 2 |
| staff_management flipped | 2 |
| missed safety_security | 1 |
| missed parking | 1 |
| missed location | 1 |
| missed elevators_access | 1 |
| missed fees_deposit | 1 |
| missed cleanliness | 1 |
| missed maintenance_repairs | 1 |
| type lived_experience -> prospective | 1 |
| missed unit_building | 1 |

### haiku: extra leasing_process (6)
- G0015 none -> neg — Do not live here. Terrible apartment complex. Zero responsiveness from the leasing office. After moving out, HighGrove paid us back the…
- G0054 none -> neg — Living here was frustration but I had an even worse was experience trying to contact management after moving out. I was sent two very…
- G0055 none -> pos — Grace did an amazing job of "onboarding" into the community. She is thorough, thoughtful and very responsive.
- G0056 none -> neg — I had a terrible experience living here. Even though the building looks nice from the outside, the units have serious structural issues.…
- G0065 none -> neg — I lived here for about 3 years before the ceiling literally collapsed and the apartments refused to fix it. For context, the roof had been…
- G0082 none -> pos — I came to tour the community and Yadira, Was so helpful & very well train, she convinced me to move forward with inquiring 3 units!, what…

### haiku: extra unit_building (5)
- G0009 none -> neg — This place is a joke! Cockroaches and bugs. AC is leaking and they don’t do anything about it. I have to live with a tote in the middle of…
- G0039 none -> pos — After living here a year and a half, I thought the highway noise from Ben White would become less annoying over time, but if anything it's…
- G0041 none -> pos — I lived at Edison for about 4 years, overall it’s a beautiful place to live and I would recommend it. Jo in the office is really helpful!
- G0050 none -> neg — Avoid This Complex—Poor Management and Unlivable Conditions. I have lived in this apartment complex and recently encountered a severe ant…
- G0060 none -> neg — this apartment complex sucks. the only good thing is the prices. we have had a roaches problem and have had multiple tickets in asking for…

### haiku: missed leasing_process (4)
- G0030 pos -> none — Moved in about two month ago, for us this is a second home but whenever we walk in the building it feels like we are on vacation. The pool…
- G0033 neg -> none — I'm all over the place with this place. After a harrowing property ownership change, I was put in touch with the nicest agent ever.…
- G0076 neg -> none — You pay a lot for very little. These are old apartments and there is something they will take away. They have Valet Trash but pickup is…
- G0095 neg -> none — Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything…

### haiku: extra maintenance_repairs (3)
- G0001 none -> neg — Let's redo the speed bumps, your contractor lied on their credentials.
- G0044 none -> pos — I have leased with the block for my entire college year, they have cheap prices and are always super helpful when any service is needed!
- G0077 none -> neg — Do NOT move here!! Pretty much every unit is infested with roaches. I had to call the city and report them before they finally did…

### haiku: missed amenities (3)
- G0034 neg -> none — Update: I just want to update this review to say that the maintenance team that serves District 53 is the best part of this place. They are…
- G0043 pos -> none — I need aesthetic and good amenities though the layout of the buildings leaves a bit to be desired as it feels like you're going in a maze…
- G0095 neg -> none — Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything…

### haiku: type lived_experience -> generic (2)
- G0018 — People can get into anywhere if they really want. For example: the almost 2 million migrants entering the country via southern border or…
- G0063 — Many of the doors are broken

### haiku: extra location (2)
- G0031 none -> pos — I really enjoy living at the 704 and have always felt super safe with all of the security within the building. We moved here in June 2022…
- G0039 none -> neg — After living here a year and a half, I thought the highway noise from Ben White would become less annoying over time, but if anything it's…

### haiku: extra cleanliness (2)
- G0038 none -> neg — Do NOT move here. Constant homeless people are breaking into cars and sleeping on the property. Cops won't even show up here when you call…
- G0048 none -> neg — This building is lipstick on a pig – everything inside is a nightmare. Besides 2/4 of the elevators working most of the year (see other…

### haiku: type staff_shoutout -> prospective (2)
- G0055 — Grace did an amazing job of "onboarding" into the community. She is thorough, thoughtful and very responsive.
- G0082 — I came to tour the community and Yadira, Was so helpful & very well train, she convinced me to move forward with inquiring 3 units!, what…

### haiku: extra amenities (2)
- G0056 none -> neg — I had a terrible experience living here. Even though the building looks nice from the outside, the units have serious structural issues.…
- G0097 none -> pos — I have been at Callaway for almost a month now and this place has felt just like home. My favorite part of the day is when I walk past Levi…

### haiku: extra unit_facilities (2)
- G0071 none -> neg — I have been a resident of the Bell since June and have had nothing but problems. First, I had a laundry list of maintenance issues that…
- G0095 none -> pos — Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything…

### haiku: staff_management flipped (2)
- G0076 neg -> pos — You pay a lot for very little. These are old apartments and there is something they will take away. They have Valet Trash but pickup is…
- G0078 pos -> neg — I only lived here a year but I loved it, apartment was a great size and I loved how updated the appliances and counters, etc were.…

### haiku: missed safety_security (1)
- G0018 neg -> none — People can get into anywhere if they really want. For example: the almost 2 million migrants entering the country via southern border or…

### haiku: missed parking (1)
- G0049 neg -> none — Super unhappy with the management. It takes multiple calls & emails to follow up with them. To add to their delayed responses, the team…

### haiku: missed location (1)
- G0049 pos -> none — Super unhappy with the management. It takes multiple calls & emails to follow up with them. To add to their delayed responses, the team…

### haiku: missed elevators_access (1)
- G0063 neg -> none — Many of the doors are broken

### haiku: missed fees_deposit (1)
- G0066 neg -> none — Yall suck, I was mislead into signing a lease with CWS the Clark on west 5th street last August and was NEVER told that the pool had a leak…

### haiku: missed cleanliness (1)
- G0071 neg -> none — I have been a resident of the Bell since June and have had nothing but problems. First, I had a laundry list of maintenance issues that…

### haiku: missed maintenance_repairs (1)
- G0076 neg -> none — You pay a lot for very little. These are old apartments and there is something they will take away. They have Valet Trash but pickup is…

### haiku: type lived_experience -> prospective (1)
- G0083 — The community is well kept, and the maintenance team - especially Angelina and Justin - has been so helpful. They’ve made the whole move…

### haiku: missed unit_building (1)
- G0095 neg -> none — Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything…
