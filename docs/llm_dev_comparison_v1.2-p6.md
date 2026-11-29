# LLM labels vs gold, dev split (schema v1.2, prompt p6)

Run 2026-11-29 on G0001–G0100 with prompt p6: the p5 prompt with a narrower leasing / onboarding clarification
(only when the review describes the leasing or move-in steps) and a new clarification that appearance words count
as `unit_building = pos` only when they describe the unit or building. Guideline and gold unchanged from p5.
Normal mode, effort low, cache warmed with one request first. 0 parse failures, 0 retries, 0 rule violations.
Haiku 5.5 $0.032 (100 reviews), Sonnet 5.5 $0.281.
Targets (from docs/labeling_and_training.md, "typical targets"): type accuracy ≥ 0.85, mean topic macro F1 ≥ 0.75.
Prediction files: `docs/llm_dev_predictions/` (sample_id instead of review_id, no text).

Caveat: still not an unbiased estimate. The guideline and clarifications were revised on these same 100 reviews.


100 labeled gold reviews (gold_v1_labels.csv).

| system | type acc | type macro F1 | mean topic macro F1 | weighted type acc | weighted topic F1 | violations |
|---|---|---|---|---|---|---|
| haiku | 0.960 | 0.842 | 0.953 | 0.961 | 0.960 | 0.0% |
| sonnet | 0.990 | 0.963 | 0.974 | 0.998 | 0.976 | 0.0% |

## haiku

Predictions: `data/processed/predictions/llm_claude-haiku-5-5_dev.csv`; rule violations 0.0%; missing 0

### Unweighted

n = 100; review type accuracy **0.960**, macro F1 0.842; mean topic macro F1 **0.953**

Review type confusion (rows = gold, columns = predicted):

| gold \ pred | lived_experience | prospective | staff_shoutout | generic |
|---|---|---|---|---|
| lived_experience | 82 | 0 | 1 | 1 |
| prospective | 0 | 6 | 0 | 0 |
| staff_shoutout | 0 | 1 | 6 | 0 |
| generic | 0 | 1 | 0 | 2 |

| topic | pos F1 | pos P | pos R | n pos | neg F1 | neg P | neg R | n neg | macro F1 |
|---|---|---|---|---|---|---|---|---|---|
| maintenance_repairs | 1.00 | 1.00 | 1.00 | 18 | 0.97 | 0.94 | 1.00 | 17 | 0.99 |
| unit_facilities | 0.86 | 0.75 | 1.00 | 3 | 0.93 | 0.88 | 1.00 | 14 | 0.90 |
| elevators_access | 1.00 | 1.00 | 1.00 | 1 | 1.00 | 1.00 | 1.00 | 13 | 1.00 |
| pests_mold | 1.00 | 1.00 | 1.00 | 1 | 1.00 | 1.00 | 1.00 | 15 | 1.00 |
| noise | 1.00 | 1.00 | 1.00 | 4 | 1.00 | 1.00 | 1.00 | 8 | 1.00 |
| cleanliness | 1.00 | 1.00 | 1.00 | 5 | 1.00 | 1.00 | 1.00 | 13 | 1.00 |
| safety_security | 1.00 | 1.00 | 1.00 | 3 | 0.97 | 1.00 | 0.94 | 18 | 0.99 |
| parking | 1.00 | 1.00 | 1.00 | 2 | 1.00 | 1.00 | 1.00 | 10 | 1.00 |
| staff_management | 0.99 | 1.00 | 0.98 | 46 | 0.98 | 0.97 | 1.00 | 32 | 0.99 |
| leasing_process | 0.89 | 0.89 | 0.89 | 9 | 0.90 | 0.93 | 0.88 | 16 | 0.90 |
| fees_deposit | 0.92 | 1.00 | 0.86 | 7 | 0.97 | 0.94 | 1.00 | 17 | 0.95 |
| amenities | 1.00 | 1.00 | 1.00 | 13 | 0.86 | 0.90 | 0.82 | 11 | 0.93 |
| unit_building | 0.97 | 0.94 | 1.00 | 17 | 0.81 | 0.73 | 0.92 | 12 | 0.89 |
| location | 0.97 | 1.00 | 0.94 | 18 | 0.67 | 0.50 | 1.00 | 1 | 0.82 |

### Weighted by sampling weight

n = 100; review type accuracy **0.961**, macro F1 0.902; mean topic macro F1 **0.960**

Review type confusion (rows = gold, columns = predicted):

| gold \ pred | lived_experience | prospective | staff_shoutout | generic |
|---|---|---|---|---|
| lived_experience | 7500.2 | 0 | 168.8 | 19.7 |
| prospective | 0 | 642.9 | 0 | 0 |
| staff_shoutout | 0 | 168.8 | 909.4 | 0 |
| generic | 0 | 19.7 | 0 | 188.5 |

| topic | pos F1 | pos P | pos R | n pos | neg F1 | neg P | neg R | n neg | macro F1 |
|---|---|---|---|---|---|---|---|---|---|
| maintenance_repairs | 1.00 | 1.00 | 1.00 | 18 | 0.97 | 0.94 | 1.00 | 17 | 0.98 |
| unit_facilities | 0.80 | 0.66 | 1.00 | 3 | 0.88 | 0.79 | 1.00 | 14 | 0.84 |
| elevators_access | 1.00 | 1.00 | 1.00 | 1 | 1.00 | 1.00 | 1.00 | 13 | 1.00 |
| pests_mold | 1.00 | 1.00 | 1.00 | 1 | 1.00 | 1.00 | 1.00 | 15 | 1.00 |
| noise | 1.00 | 1.00 | 1.00 | 4 | 1.00 | 1.00 | 1.00 | 8 | 1.00 |
| cleanliness | 1.00 | 1.00 | 1.00 | 5 | 1.00 | 1.00 | 1.00 | 13 | 1.00 |
| safety_security | 1.00 | 1.00 | 1.00 | 3 | 0.99 | 1.00 | 0.98 | 18 | 0.99 |
| parking | 1.00 | 1.00 | 1.00 | 2 | 1.00 | 1.00 | 1.00 | 10 | 1.00 |
| staff_management | 1.00 | 1.00 | 0.99 | 46 | 0.99 | 0.98 | 1.00 | 32 | 0.99 |
| leasing_process | 0.89 | 0.89 | 0.89 | 9 | 0.94 | 0.97 | 0.91 | 16 | 0.92 |
| fees_deposit | 0.95 | 1.00 | 0.91 | 7 | 0.97 | 0.93 | 1.00 | 17 | 0.96 |
| amenities | 1.00 | 1.00 | 1.00 | 13 | 0.91 | 0.94 | 0.88 | 11 | 0.96 |
| unit_building | 1.00 | 0.99 | 1.00 | 17 | 0.76 | 0.64 | 0.92 | 12 | 0.88 |
| location | 0.98 | 1.00 | 0.96 | 18 | 0.87 | 0.77 | 1.00 | 1 | 0.92 |

## sonnet

Predictions: `data/processed/predictions/llm_claude-sonnet-5-5_dev.csv`; rule violations 0.0%; missing 0

### Unweighted

n = 100; review type accuracy **0.990**, macro F1 0.963; mean topic macro F1 **0.974**

Review type confusion (rows = gold, columns = predicted):

| gold \ pred | lived_experience | prospective | staff_shoutout | generic |
|---|---|---|---|---|
| lived_experience | 83 | 0 | 0 | 1 |
| prospective | 0 | 6 | 0 | 0 |
| staff_shoutout | 0 | 0 | 7 | 0 |
| generic | 0 | 0 | 0 | 3 |

| topic | pos F1 | pos P | pos R | n pos | neg F1 | neg P | neg R | n neg | macro F1 |
|---|---|---|---|---|---|---|---|---|---|
| maintenance_repairs | 0.95 | 0.90 | 1.00 | 18 | 1.00 | 1.00 | 1.00 | 17 | 0.97 |
| unit_facilities | 0.86 | 0.75 | 1.00 | 3 | 0.96 | 1.00 | 0.93 | 14 | 0.91 |
| elevators_access | 1.00 | 1.00 | 1.00 | 1 | 1.00 | 1.00 | 1.00 | 13 | 1.00 |
| pests_mold | 1.00 | 1.00 | 1.00 | 1 | 1.00 | 1.00 | 1.00 | 15 | 1.00 |
| noise | 1.00 | 1.00 | 1.00 | 4 | 1.00 | 1.00 | 1.00 | 8 | 1.00 |
| cleanliness | 1.00 | 1.00 | 1.00 | 5 | 1.00 | 1.00 | 1.00 | 13 | 1.00 |
| safety_security | 1.00 | 1.00 | 1.00 | 3 | 0.97 | 1.00 | 0.94 | 18 | 0.99 |
| parking | 1.00 | 1.00 | 1.00 | 2 | 1.00 | 1.00 | 1.00 | 10 | 1.00 |
| staff_management | 0.99 | 1.00 | 0.98 | 46 | 0.97 | 0.97 | 0.97 | 32 | 0.98 |
| leasing_process | 0.89 | 0.89 | 0.89 | 9 | 0.90 | 0.93 | 0.88 | 16 | 0.90 |
| fees_deposit | 0.92 | 1.00 | 0.86 | 7 | 0.97 | 0.94 | 1.00 | 17 | 0.95 |
| amenities | 1.00 | 1.00 | 1.00 | 13 | 1.00 | 1.00 | 1.00 | 11 | 1.00 |
| unit_building | 0.97 | 1.00 | 0.94 | 17 | 0.96 | 1.00 | 0.92 | 12 | 0.96 |
| location | 0.97 | 1.00 | 0.94 | 18 | 1.00 | 1.00 | 1.00 | 1 | 0.99 |

### Weighted by sampling weight

n = 100; review type accuracy **0.998**, macro F1 0.988; mean topic macro F1 **0.976**

Review type confusion (rows = gold, columns = predicted):

| gold \ pred | lived_experience | prospective | staff_shoutout | generic |
|---|---|---|---|---|
| lived_experience | 7669.1 | 0 | 0 | 19.7 |
| prospective | 0 | 642.9 | 0 | 0 |
| staff_shoutout | 0 | 0 | 1078.2 | 0 |
| generic | 0 | 0 | 0 | 208.2 |

| topic | pos F1 | pos P | pos R | n pos | neg F1 | neg P | neg R | n neg | macro F1 |
|---|---|---|---|---|---|---|---|---|---|
| maintenance_repairs | 0.93 | 0.87 | 1.00 | 18 | 1.00 | 1.00 | 1.00 | 17 | 0.96 |
| unit_facilities | 0.80 | 0.66 | 1.00 | 3 | 0.98 | 1.00 | 0.96 | 14 | 0.89 |
| elevators_access | 1.00 | 1.00 | 1.00 | 1 | 1.00 | 1.00 | 1.00 | 13 | 1.00 |
| pests_mold | 1.00 | 1.00 | 1.00 | 1 | 1.00 | 1.00 | 1.00 | 15 | 1.00 |
| noise | 1.00 | 1.00 | 1.00 | 4 | 1.00 | 1.00 | 1.00 | 8 | 1.00 |
| cleanliness | 1.00 | 1.00 | 1.00 | 5 | 1.00 | 1.00 | 1.00 | 13 | 1.00 |
| safety_security | 1.00 | 1.00 | 1.00 | 3 | 0.99 | 1.00 | 0.98 | 18 | 0.99 |
| parking | 1.00 | 1.00 | 1.00 | 2 | 1.00 | 1.00 | 1.00 | 10 | 1.00 |
| staff_management | 1.00 | 1.00 | 1.00 | 46 | 0.97 | 0.99 | 0.96 | 32 | 0.99 |
| leasing_process | 0.93 | 0.97 | 0.89 | 9 | 0.91 | 0.92 | 0.90 | 16 | 0.92 |
| fees_deposit | 0.95 | 1.00 | 0.91 | 7 | 0.97 | 0.93 | 1.00 | 17 | 0.96 |
| amenities | 1.00 | 1.00 | 1.00 | 13 | 1.00 | 1.00 | 1.00 | 11 | 1.00 |
| unit_building | 0.96 | 1.00 | 0.93 | 17 | 0.96 | 1.00 | 0.92 | 12 | 0.96 |
| location | 0.98 | 1.00 | 0.96 | 18 | 1.00 | 1.00 | 1.00 | 1 | 0.99 |

# Disagreements by pattern

Pattern names: `extra X` = model set X where gold is empty; `missed X` = gold set X, model empty; `X flipped` = opposite polarity. Each line: sample_id, gold -> model, start of the review text.

## haiku: 27 disagreements in 100 reviews

| pattern | count |
|---|---|
| extra unit_building | 5 |
| extra unit_facilities | 3 |
| missed leasing_process | 3 |
| missed amenities | 2 |
| extra leasing_process | 2 |
| extra maintenance_repairs | 1 |
| type lived_experience -> staff_shoutout | 1 |
| type lived_experience -> generic | 1 |
| missed safety_security | 1 |
| extra location | 1 |
| missed location | 1 |
| extra amenities | 1 |
| fees_deposit flipped | 1 |
| staff_management flipped | 1 |
| type generic -> prospective | 1 |
| type staff_shoutout -> prospective | 1 |
| missed unit_building | 1 |

### haiku: extra unit_building (5)
- G0009 none -> neg — This place is a joke! Cockroaches and bugs. AC is leaking and they don’t do anything about it. I have to live with a tote in the middle of…
- G0039 none -> pos — After living here a year and a half, I thought the highway noise from Ben White would become less annoying over time, but if anything it's…
- G0050 none -> neg — Avoid This Complex—Poor Management and Unlivable Conditions. I have lived in this apartment complex and recently encountered a severe ant…
- G0057 none -> neg — We had a terrible experience there.it started off pretty good but quickly turned bad. If you’re considering living here please take the…
- G0060 none -> neg — this apartment complex sucks. the only good thing is the prices. we have had a roaches problem and have had multiple tickets in asking for…

### haiku: extra unit_facilities (3)
- G0020 none -> neg — The apartment staff here is top-notch! Always courteous and helpful with questions and help requests. I have been here approx. 6 months and…
- G0071 none -> neg — I have been a resident of the Bell since June and have had nothing but problems. First, I had a laundry list of maintenance issues that…
- G0095 none -> pos — Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything…

### haiku: missed leasing_process (3)
- G0030 pos -> none — Moved in about two month ago, for us this is a second home but whenever we walk in the building it feels like we are on vacation. The pool…
- G0076 neg -> none — You pay a lot for very little. These are old apartments and there is something they will take away. They have Valet Trash but pickup is…
- G0095 neg -> none — Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything…

### haiku: missed amenities (2)
- G0034 neg -> none — Update: I just want to update this review to say that the maintenance team that serves District 53 is the best part of this place. They are…
- G0095 neg -> none — Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything…

### haiku: extra leasing_process (2)
- G0079 none -> neg — Initial experience could have been better
- G0082 none -> pos — I came to tour the community and Yadira, Was so helpful & very well train, she convinced me to move forward with inquiring 3 units!, what…

### haiku: extra maintenance_repairs (1)
- G0001 none -> neg — Let's redo the speed bumps, your contractor lied on their credentials.

### haiku: type lived_experience -> staff_shoutout (1)
- G0010 — I've lived in several apartment buildings in both Houston and Austin, and Aura Thirty2 is by far the best experience I've had. The manager…

### haiku: type lived_experience -> generic (1)
- G0018 — People can get into anywhere if they really want. For example: the almost 2 million migrants entering the country via southern border or…

### haiku: missed safety_security (1)
- G0018 neg -> none — People can get into anywhere if they really want. For example: the almost 2 million migrants entering the country via southern border or…

### haiku: extra location (1)
- G0039 none -> neg — After living here a year and a half, I thought the highway noise from Ben White would become less annoying over time, but if anything it's…

### haiku: missed location (1)
- G0049 pos -> none — Super unhappy with the management. It takes multiple calls & emails to follow up with them. To add to their delayed responses, the team…

### haiku: extra amenities (1)
- G0056 none -> neg — I had a terrible experience living here. Even though the building looks nice from the outside, the units have serious structural issues.…

### haiku: fees_deposit flipped (1)
- G0065 pos -> neg — I lived here for about 3 years before the ceiling literally collapsed and the apartments refused to fix it. For context, the roof had been…

### haiku: staff_management flipped (1)
- G0078 pos -> neg — I only lived here a year but I loved it, apartment was a great size and I loved how updated the appliances and counters, etc were.…

### haiku: type generic -> prospective (1)
- G0079 — Initial experience could have been better

### haiku: type staff_shoutout -> prospective (1)
- G0082 — I came to tour the community and Yadira, Was so helpful & very well train, she convinced me to move forward with inquiring 3 units!, what…

### haiku: missed unit_building (1)
- G0095 neg -> none — Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything…

## sonnet: 17 disagreements in 100 reviews

| pattern | count |
|---|---|
| missed leasing_process | 3 |
| extra leasing_process | 2 |
| missed unit_building | 2 |
| extra maintenance_repairs | 2 |
| type lived_experience -> generic | 1 |
| missed safety_security | 1 |
| missed unit_facilities | 1 |
| staff_management flipped | 1 |
| missed location | 1 |
| missed staff_management | 1 |
| fees_deposit flipped | 1 |
| extra unit_facilities | 1 |

### sonnet: missed leasing_process (3)
- G0078 neg -> none — I only lived here a year but I loved it, apartment was a great size and I loved how updated the appliances and counters, etc were.…
- G0083 pos -> none — The community is well kept, and the maintenance team - especially Angelina and Justin - has been so helpful. They’ve made the whole move…
- G0095 neg -> none — Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything…

### sonnet: extra leasing_process (2)
- G0004 none -> pos — Went on a tour with Sarah and she was very professional and helpful with my questions regarding the complex. Great location and front…
- G0071 none -> neg — I have been a resident of the Bell since June and have had nothing but problems. First, I had a laundry list of maintenance issues that…

### sonnet: missed unit_building (2)
- G0020 pos -> none — The apartment staff here is top-notch! Always courteous and helpful with questions and help requests. I have been here approx. 6 months and…
- G0095 neg -> none — Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything…

### sonnet: extra maintenance_repairs (2)
- G0044 none -> pos — I have leased with the block for my entire college year, they have cheap prices and are always super helpful when any service is needed!
- G0083 none -> pos — The community is well kept, and the maintenance team - especially Angelina and Justin - has been so helpful. They’ve made the whole move…

### sonnet: type lived_experience -> generic (1)
- G0018 — People can get into anywhere if they really want. For example: the almost 2 million migrants entering the country via southern border or…

### sonnet: missed safety_security (1)
- G0018 neg -> none — People can get into anywhere if they really want. For example: the almost 2 million migrants entering the country via southern border or…

### sonnet: missed unit_facilities (1)
- G0025 neg -> none — Our experience has been pretty good at Canyon Creek. There have a number of maintenance issues due to the apartments being a little older,…

### sonnet: staff_management flipped (1)
- G0033 pos -> neg — I'm all over the place with this place. After a harrowing property ownership change, I was put in touch with the nicest agent ever.…

### sonnet: missed location (1)
- G0049 pos -> none — Super unhappy with the management. It takes multiple calls & emails to follow up with them. To add to their delayed responses, the team…

### sonnet: missed staff_management (1)
- G0060 neg -> none — this apartment complex sucks. the only good thing is the prices. we have had a roaches problem and have had multiple tickets in asking for…

### sonnet: fees_deposit flipped (1)
- G0065 pos -> neg — I lived here for about 3 years before the ceiling literally collapsed and the apartments refused to fix it. For context, the roof had been…

### sonnet: extra unit_facilities (1)
- G0095 none -> pos — Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything…

# p3 → p5 → p6

All runs scored against the current gold (after the 7 + 4 dev fixes).

| run | type acc | mean topic macro F1 | weighted type acc | weighted topic F1 |
|---|---|---|---|---|
| haiku p3 | 0.950 | 0.945 | 0.942 | 0.953 |
| haiku p5 | 0.950 | 0.949 | 0.928 | 0.952 |
| haiku p6 | 0.960 | 0.953 | 0.961 | 0.960 |
| sonnet p3 | 0.980 | 0.957 | 0.980 | 0.961 |
| sonnet p5 | 0.970 | 0.964 | 0.963 | 0.966 |
| sonnet p6 | 0.990 | 0.974 | 0.998 | 0.976 |

Per-topic macro F1 (unweighted):

| topic | haiku p3 | haiku p5 | haiku p6 | sonnet p3 | sonnet p5 | sonnet p6 |
|---|---|---|---|---|---|---|
| maintenance_repairs | 0.97 | 0.97 | 0.99 | 0.99 | 1.00 | 0.97 |
| unit_facilities | 0.91 | 0.90 | 0.90 | 0.89 | 0.89 | 0.91 |
| elevators_access | 0.98 | 1.00 | 1.00 | 0.98 | 1.00 | 1.00 |
| pests_mold | 1.00 | 0.98 | 1.00 | 1.00 | 0.98 | 1.00 |
| noise | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| cleanliness | 0.96 | 1.00 | 1.00 | 0.98 | 1.00 | 1.00 |
| safety_security | 0.99 | 0.99 | 0.99 | 0.99 | 0.99 | 0.99 |
| parking | 0.97 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| staff_management | 0.97 | 1.00 | 0.99 | 0.96 | 0.98 | 0.98 |
| leasing_process | 0.87 | 0.88 | 0.90 | 0.86 | 0.87 | 0.90 |
| fees_deposit | 0.98 | 0.95 | 0.95 | 0.86 | 0.89 | 0.95 |
| amenities | 0.91 | 0.93 | 0.93 | 0.98 | 0.98 | 1.00 |
| unit_building | 0.91 | 0.87 | 0.89 | 0.93 | 0.94 | 0.96 |
| location | 0.81 | 0.82 | 0.82 | 0.99 | 0.97 | 0.99 |

## haiku: wrong cells 32 (p5) → 27 (p6); 11 fixed, 6 broken

Fixed:
- G0020 pests_mold: neg → none (gold none)
- G0020 unit_building: none → pos (gold pos)
- G0030 unit_building: pos → none (gold none)
- G0031 unit_building: pos → none (gold none)
- G0032 unit_building: neg → none (gold none)
- G0044 maintenance_repairs: pos → none (gold none)
- G0055 leasing_process: pos → none (gold none)
- G0055 review_type: prospective → staff_shoutout (gold staff_shoutout)
- G0071 leasing_process: neg → none (gold none)
- G0078 leasing_process: none → neg (gold neg)
- G0083 review_type: prospective → lived_experience (gold lived_experience)

Broken:
- G0009 unit_building: none → neg (gold none)
- G0030 leasing_process: pos → none (gold pos)
- G0050 unit_building: none → neg (gold none)
- G0078 staff_management: pos → neg (gold pos)
- G0079 leasing_process: none → neg (gold none)
- G0079 review_type: generic → prospective (gold generic)

## sonnet: wrong cells 24 (p5) → 17 (p6); 9 fixed, 2 broken

Fixed:
- G0031 location: pos → none (gold none)
- G0055 leasing_process: pos → none (gold none)
- G0055 review_type: prospective → staff_shoutout (gold staff_shoutout)
- G0060 fees_deposit: neg → pos (gold pos)
- G0060 unit_building: neg → none (gold none)
- G0071 amenities: neg → none (gold none)
- G0071 unit_facilities: neg → none (gold none)
- G0076 pests_mold: none → neg (gold neg)
- G0094 review_type: lived_experience → staff_shoutout (gold staff_shoutout)

Broken:
- G0044 maintenance_repairs: none → pos (gold none)
- G0083 maintenance_repairs: none → pos (gold none)

# Both models agree against gold (p6)

7 cells where Haiku p6 and Sonnet p6 give the same label and it differs from gold.

| sample_id | field | gold | both models | review (start) |
|---|---|---|---|---|
| G0018 | review_type | lived_experience | generic | People can get into anywhere if they really want. For example: the almost 2 million migrants entering the country via southern border or… |
| G0018 | safety_security | neg | none | People can get into anywhere if they really want. For example: the almost 2 million migrants entering the country via southern border or… |
| G0049 | location | pos | none | Super unhappy with the management. It takes multiple calls & emails to follow up with them. To add to their delayed responses, the team… |
| G0065 | fees_deposit | pos | neg | I lived here for about 3 years before the ceiling literally collapsed and the apartments refused to fix it. For context, the roof had been… |
| G0095 | leasing_process | neg | none | Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything… |
| G0095 | unit_building | neg | none | Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything… |
| G0095 | unit_facilities | none | pos | Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything… |
