# LLM labels vs gold, dev split (schema v1.2, prompt p5)

Run 2026-11-29 on G0001–G0100 with prompt p5 (commit fc1086e), effort low, cache warmed with one request before
the concurrent calls. 0 parse failures, 0 retries, 0 rule violations for both models.
Haiku 5.5 $0.031 (100 reviews), Sonnet 5.5 $0.278. Gold = current workbook after the 7 + 4 dev fixes.
Targets: review type accuracy ≥ 0.85, mean topic macro F1 ≥ 0.75. Sections at the end: p3 → p5 change, cells where
both models agree against gold, cost projections. Prediction files (sample_id instead of review_id, no text):
`docs/llm_dev_predictions/`.

Caveat: still not an unbiased estimate. The guideline was revised on these same 100 reviews; the test split decides.


100 labeled gold reviews (gold_v1_labels.csv).

| system | type acc | type macro F1 | mean topic macro F1 | weighted type acc | weighted topic F1 | violations |
|---|---|---|---|---|---|---|
| haiku | 0.950 | 0.852 | 0.949 | 0.928 | 0.952 | 0.0% |
| sonnet | 0.970 | 0.900 | 0.964 | 0.963 | 0.966 | 0.0% |

## haiku

Predictions: `data/processed/predictions/llm_claude-haiku-5-5_dev.csv`; rule violations 0.0%; missing 0

### Unweighted

n = 100; review type accuracy **0.950**, macro F1 0.852; mean topic macro F1 **0.949**

Review type confusion (rows = gold, columns = predicted):

| gold \ pred | lived_experience | prospective | staff_shoutout | generic |
|---|---|---|---|---|
| lived_experience | 81 | 1 | 1 | 1 |
| prospective | 0 | 6 | 0 | 0 |
| staff_shoutout | 0 | 2 | 5 | 0 |
| generic | 0 | 0 | 0 | 3 |

| topic | pos F1 | pos P | pos R | n pos | neg F1 | neg P | neg R | n neg | macro F1 |
|---|---|---|---|---|---|---|---|---|---|
| maintenance_repairs | 0.97 | 0.95 | 1.00 | 18 | 0.97 | 0.94 | 1.00 | 17 | 0.97 |
| unit_facilities | 0.86 | 0.75 | 1.00 | 3 | 0.93 | 0.88 | 1.00 | 14 | 0.90 |
| elevators_access | 1.00 | 1.00 | 1.00 | 1 | 1.00 | 1.00 | 1.00 | 13 | 1.00 |
| pests_mold | 1.00 | 1.00 | 1.00 | 1 | 0.97 | 0.94 | 1.00 | 15 | 0.98 |
| noise | 1.00 | 1.00 | 1.00 | 4 | 1.00 | 1.00 | 1.00 | 8 | 1.00 |
| cleanliness | 1.00 | 1.00 | 1.00 | 5 | 1.00 | 1.00 | 1.00 | 13 | 1.00 |
| safety_security | 1.00 | 1.00 | 1.00 | 3 | 0.97 | 1.00 | 0.94 | 18 | 0.99 |
| parking | 1.00 | 1.00 | 1.00 | 2 | 1.00 | 1.00 | 1.00 | 10 | 1.00 |
| staff_management | 1.00 | 1.00 | 1.00 | 46 | 1.00 | 1.00 | 1.00 | 32 | 1.00 |
| leasing_process | 0.90 | 0.82 | 1.00 | 9 | 0.87 | 0.93 | 0.81 | 16 | 0.88 |
| fees_deposit | 0.92 | 1.00 | 0.86 | 7 | 0.97 | 0.94 | 1.00 | 17 | 0.95 |
| amenities | 1.00 | 1.00 | 1.00 | 13 | 0.86 | 0.90 | 0.82 | 11 | 0.93 |
| unit_building | 0.89 | 0.84 | 0.94 | 17 | 0.85 | 0.79 | 0.92 | 12 | 0.87 |
| location | 0.97 | 1.00 | 0.94 | 18 | 0.67 | 0.50 | 1.00 | 1 | 0.82 |

### Weighted by sampling weight

n = 100; review type accuracy **0.928**, macro F1 0.848; mean topic macro F1 **0.952**

Review type confusion (rows = gold, columns = predicted):

| gold \ pred | lived_experience | prospective | staff_shoutout | generic |
|---|---|---|---|---|
| lived_experience | 7331.4 | 168.8 | 168.8 | 19.7 |
| prospective | 0 | 642.9 | 0 | 0 |
| staff_shoutout | 0 | 337.7 | 740.5 | 0 |
| generic | 0 | 0 | 0 | 208.2 |

| topic | pos F1 | pos P | pos R | n pos | neg F1 | neg P | neg R | n neg | macro F1 |
|---|---|---|---|---|---|---|---|---|---|
| maintenance_repairs | 0.96 | 0.93 | 1.00 | 18 | 0.97 | 0.94 | 1.00 | 17 | 0.97 |
| unit_facilities | 0.80 | 0.66 | 1.00 | 3 | 0.88 | 0.79 | 1.00 | 14 | 0.84 |
| elevators_access | 1.00 | 1.00 | 1.00 | 1 | 1.00 | 1.00 | 1.00 | 13 | 1.00 |
| pests_mold | 1.00 | 1.00 | 1.00 | 1 | 0.90 | 0.82 | 1.00 | 15 | 0.95 |
| noise | 1.00 | 1.00 | 1.00 | 4 | 1.00 | 1.00 | 1.00 | 8 | 1.00 |
| cleanliness | 1.00 | 1.00 | 1.00 | 5 | 1.00 | 1.00 | 1.00 | 13 | 1.00 |
| safety_security | 1.00 | 1.00 | 1.00 | 3 | 0.99 | 1.00 | 0.98 | 18 | 0.99 |
| parking | 1.00 | 1.00 | 1.00 | 2 | 1.00 | 1.00 | 1.00 | 10 | 1.00 |
| staff_management | 1.00 | 1.00 | 1.00 | 46 | 1.00 | 1.00 | 1.00 | 32 | 1.00 |
| leasing_process | 0.90 | 0.82 | 1.00 | 9 | 0.89 | 0.91 | 0.86 | 16 | 0.89 |
| fees_deposit | 0.95 | 1.00 | 0.91 | 7 | 0.97 | 0.93 | 1.00 | 17 | 0.96 |
| amenities | 1.00 | 1.00 | 1.00 | 13 | 0.91 | 0.94 | 0.88 | 11 | 0.96 |
| unit_building | 0.89 | 0.86 | 0.93 | 17 | 0.80 | 0.70 | 0.92 | 12 | 0.84 |
| location | 0.98 | 1.00 | 0.96 | 18 | 0.87 | 0.77 | 1.00 | 1 | 0.92 |

## sonnet

Predictions: `data/processed/predictions/llm_claude-sonnet-5-5_dev.csv`; rule violations 0.0%; missing 0

### Unweighted

n = 100; review type accuracy **0.970**, macro F1 0.900; mean topic macro F1 **0.964**

Review type confusion (rows = gold, columns = predicted):

| gold \ pred | lived_experience | prospective | staff_shoutout | generic |
|---|---|---|---|---|
| lived_experience | 83 | 0 | 0 | 1 |
| prospective | 0 | 6 | 0 | 0 |
| staff_shoutout | 1 | 1 | 5 | 0 |
| generic | 0 | 0 | 0 | 3 |

| topic | pos F1 | pos P | pos R | n pos | neg F1 | neg P | neg R | n neg | macro F1 |
|---|---|---|---|---|---|---|---|---|---|
| maintenance_repairs | 1.00 | 1.00 | 1.00 | 18 | 1.00 | 1.00 | 1.00 | 17 | 1.00 |
| unit_facilities | 0.86 | 0.75 | 1.00 | 3 | 0.93 | 0.93 | 0.93 | 14 | 0.89 |
| elevators_access | 1.00 | 1.00 | 1.00 | 1 | 1.00 | 1.00 | 1.00 | 13 | 1.00 |
| pests_mold | 1.00 | 1.00 | 1.00 | 1 | 0.97 | 1.00 | 0.93 | 15 | 0.98 |
| noise | 1.00 | 1.00 | 1.00 | 4 | 1.00 | 1.00 | 1.00 | 8 | 1.00 |
| cleanliness | 1.00 | 1.00 | 1.00 | 5 | 1.00 | 1.00 | 1.00 | 13 | 1.00 |
| safety_security | 1.00 | 1.00 | 1.00 | 3 | 0.97 | 1.00 | 0.94 | 18 | 0.99 |
| parking | 1.00 | 1.00 | 1.00 | 2 | 1.00 | 1.00 | 1.00 | 10 | 1.00 |
| staff_management | 0.99 | 1.00 | 0.98 | 46 | 0.97 | 0.97 | 0.97 | 32 | 0.98 |
| leasing_process | 0.84 | 0.80 | 0.89 | 9 | 0.90 | 0.93 | 0.88 | 16 | 0.87 |
| fees_deposit | 0.83 | 1.00 | 0.71 | 7 | 0.94 | 0.89 | 1.00 | 17 | 0.89 |
| amenities | 1.00 | 1.00 | 1.00 | 13 | 0.96 | 0.92 | 1.00 | 11 | 0.98 |
| unit_building | 0.97 | 1.00 | 0.94 | 17 | 0.92 | 0.92 | 0.92 | 12 | 0.94 |
| location | 0.94 | 0.94 | 0.94 | 18 | 1.00 | 1.00 | 1.00 | 1 | 0.97 |

### Weighted by sampling weight

n = 100; review type accuracy **0.963**, macro F1 0.910; mean topic macro F1 **0.966**

Review type confusion (rows = gold, columns = predicted):

| gold \ pred | lived_experience | prospective | staff_shoutout | generic |
|---|---|---|---|---|
| lived_experience | 7669.1 | 0 | 0 | 19.7 |
| prospective | 0 | 642.9 | 0 | 0 |
| staff_shoutout | 168.8 | 168.8 | 740.5 | 0 |
| generic | 0 | 0 | 0 | 208.2 |

| topic | pos F1 | pos P | pos R | n pos | neg F1 | neg P | neg R | n neg | macro F1 |
|---|---|---|---|---|---|---|---|---|---|
| maintenance_repairs | 1.00 | 1.00 | 1.00 | 18 | 1.00 | 1.00 | 1.00 | 17 | 1.00 |
| unit_facilities | 0.80 | 0.66 | 1.00 | 3 | 0.94 | 0.93 | 0.96 | 14 | 0.87 |
| elevators_access | 1.00 | 1.00 | 1.00 | 1 | 1.00 | 1.00 | 1.00 | 13 | 1.00 |
| pests_mold | 1.00 | 1.00 | 1.00 | 1 | 0.98 | 1.00 | 0.96 | 15 | 0.99 |
| noise | 1.00 | 1.00 | 1.00 | 4 | 1.00 | 1.00 | 1.00 | 8 | 1.00 |
| cleanliness | 1.00 | 1.00 | 1.00 | 5 | 1.00 | 1.00 | 1.00 | 13 | 1.00 |
| safety_security | 1.00 | 1.00 | 1.00 | 3 | 0.99 | 1.00 | 0.98 | 18 | 0.99 |
| parking | 1.00 | 1.00 | 1.00 | 2 | 1.00 | 1.00 | 1.00 | 10 | 1.00 |
| staff_management | 1.00 | 1.00 | 1.00 | 46 | 0.97 | 0.99 | 0.96 | 32 | 0.99 |
| leasing_process | 0.88 | 0.87 | 0.89 | 9 | 0.91 | 0.92 | 0.90 | 16 | 0.89 |
| fees_deposit | 0.90 | 1.00 | 0.81 | 7 | 0.93 | 0.88 | 1.00 | 17 | 0.92 |
| amenities | 1.00 | 1.00 | 1.00 | 13 | 0.95 | 0.90 | 1.00 | 11 | 0.97 |
| unit_building | 0.96 | 1.00 | 0.93 | 17 | 0.90 | 0.88 | 0.92 | 12 | 0.93 |
| location | 0.92 | 0.89 | 0.96 | 18 | 1.00 | 1.00 | 1.00 | 1 | 0.96 |

# Disagreements by pattern

Pattern names: `extra X` = model set X where gold is empty; `missed X` = gold set X, model empty; `X flipped` = opposite polarity. Each line: sample_id, gold -> model, start of the review text.

## haiku: 32 disagreements in 100 reviews

| pattern | count |
|---|---|
| extra unit_building | 6 |
| extra unit_facilities | 3 |
| extra leasing_process | 3 |
| missed leasing_process | 3 |
| extra maintenance_repairs | 2 |
| missed unit_building | 2 |
| missed amenities | 2 |
| type staff_shoutout -> prospective | 2 |
| type lived_experience -> staff_shoutout | 1 |
| type lived_experience -> generic | 1 |
| missed safety_security | 1 |
| extra pests_mold | 1 |
| extra location | 1 |
| missed location | 1 |
| extra amenities | 1 |
| fees_deposit flipped | 1 |
| type lived_experience -> prospective | 1 |

### haiku: extra unit_building (6)
- G0030 none -> pos — Moved in about two month ago, for us this is a second home but whenever we walk in the building it feels like we are on vacation. The pool…
- G0031 none -> pos — I really enjoy living at the 704 and have always felt super safe with all of the security within the building. We moved here in June 2022…
- G0032 none -> neg — Avoid this place! Poor communication, horrible living conditions, apathy and indifference to any issues. the front office is extremely…
- G0039 none -> pos — After living here a year and a half, I thought the highway noise from Ben White would become less annoying over time, but if anything it's…
- G0057 none -> neg — We had a terrible experience there.it started off pretty good but quickly turned bad. If you’re considering living here please take the…
- G0060 none -> neg — this apartment complex sucks. the only good thing is the prices. we have had a roaches problem and have had multiple tickets in asking for…

### haiku: extra unit_facilities (3)
- G0020 none -> neg — The apartment staff here is top-notch! Always courteous and helpful with questions and help requests. I have been here approx. 6 months and…
- G0071 none -> neg — I have been a resident of the Bell since June and have had nothing but problems. First, I had a laundry list of maintenance issues that…
- G0095 none -> pos — Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything…

### haiku: extra leasing_process (3)
- G0055 none -> pos — Grace did an amazing job of "onboarding" into the community. She is thorough, thoughtful and very responsive.
- G0071 none -> neg — I have been a resident of the Bell since June and have had nothing but problems. First, I had a laundry list of maintenance issues that…
- G0082 none -> pos — I came to tour the community and Yadira, Was so helpful & very well train, she convinced me to move forward with inquiring 3 units!, what…

### haiku: missed leasing_process (3)
- G0076 neg -> none — You pay a lot for very little. These are old apartments and there is something they will take away. They have Valet Trash but pickup is…
- G0078 neg -> none — I only lived here a year but I loved it, apartment was a great size and I loved how updated the appliances and counters, etc were.…
- G0095 neg -> none — Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything…

### haiku: extra maintenance_repairs (2)
- G0001 none -> neg — Let's redo the speed bumps, your contractor lied on their credentials.
- G0044 none -> pos — I have leased with the block for my entire college year, they have cheap prices and are always super helpful when any service is needed!

### haiku: missed unit_building (2)
- G0020 pos -> none — The apartment staff here is top-notch! Always courteous and helpful with questions and help requests. I have been here approx. 6 months and…
- G0095 neg -> none — Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything…

### haiku: missed amenities (2)
- G0034 neg -> none — Update: I just want to update this review to say that the maintenance team that serves District 53 is the best part of this place. They are…
- G0095 neg -> none — Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything…

### haiku: type staff_shoutout -> prospective (2)
- G0055 — Grace did an amazing job of "onboarding" into the community. She is thorough, thoughtful and very responsive.
- G0082 — I came to tour the community and Yadira, Was so helpful & very well train, she convinced me to move forward with inquiring 3 units!, what…

### haiku: type lived_experience -> staff_shoutout (1)
- G0010 — I've lived in several apartment buildings in both Houston and Austin, and Aura Thirty2 is by far the best experience I've had. The manager…

### haiku: type lived_experience -> generic (1)
- G0018 — People can get into anywhere if they really want. For example: the almost 2 million migrants entering the country via southern border or…

### haiku: missed safety_security (1)
- G0018 neg -> none — People can get into anywhere if they really want. For example: the almost 2 million migrants entering the country via southern border or…

### haiku: extra pests_mold (1)
- G0020 none -> neg — The apartment staff here is top-notch! Always courteous and helpful with questions and help requests. I have been here approx. 6 months and…

### haiku: extra location (1)
- G0039 none -> neg — After living here a year and a half, I thought the highway noise from Ben White would become less annoying over time, but if anything it's…

### haiku: missed location (1)
- G0049 pos -> none — Super unhappy with the management. It takes multiple calls & emails to follow up with them. To add to their delayed responses, the team…

### haiku: extra amenities (1)
- G0056 none -> neg — I had a terrible experience living here. Even though the building looks nice from the outside, the units have serious structural issues.…

### haiku: fees_deposit flipped (1)
- G0065 pos -> neg — I lived here for about 3 years before the ceiling literally collapsed and the apartments refused to fix it. For context, the roof had been…

### haiku: type lived_experience -> prospective (1)
- G0083 — The community is well kept, and the maintenance team - especially Angelina and Justin - has been so helpful. They’ve made the whole move…

## sonnet: 24 disagreements in 100 reviews

| pattern | count |
|---|---|
| extra leasing_process | 3 |
| missed leasing_process | 3 |
| missed unit_building | 2 |
| fees_deposit flipped | 2 |
| extra unit_facilities | 2 |
| type lived_experience -> generic | 1 |
| missed safety_security | 1 |
| missed unit_facilities | 1 |
| extra location | 1 |
| staff_management flipped | 1 |
| missed location | 1 |
| type staff_shoutout -> prospective | 1 |
| missed staff_management | 1 |
| extra unit_building | 1 |
| extra amenities | 1 |
| missed pests_mold | 1 |
| type staff_shoutout -> lived_experience | 1 |

### sonnet: extra leasing_process (3)
- G0004 none -> pos — Went on a tour with Sarah and she was very professional and helpful with my questions regarding the complex. Great location and front…
- G0055 none -> pos — Grace did an amazing job of "onboarding" into the community. She is thorough, thoughtful and very responsive.
- G0071 none -> neg — I have been a resident of the Bell since June and have had nothing but problems. First, I had a laundry list of maintenance issues that…

### sonnet: missed leasing_process (3)
- G0078 neg -> none — I only lived here a year but I loved it, apartment was a great size and I loved how updated the appliances and counters, etc were.…
- G0083 pos -> none — The community is well kept, and the maintenance team - especially Angelina and Justin - has been so helpful. They’ve made the whole move…
- G0095 neg -> none — Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything…

### sonnet: missed unit_building (2)
- G0020 pos -> none — The apartment staff here is top-notch! Always courteous and helpful with questions and help requests. I have been here approx. 6 months and…
- G0095 neg -> none — Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything…

### sonnet: fees_deposit flipped (2)
- G0060 pos -> neg — this apartment complex sucks. the only good thing is the prices. we have had a roaches problem and have had multiple tickets in asking for…
- G0065 pos -> neg — I lived here for about 3 years before the ceiling literally collapsed and the apartments refused to fix it. For context, the roof had been…

### sonnet: extra unit_facilities (2)
- G0071 none -> neg — I have been a resident of the Bell since June and have had nothing but problems. First, I had a laundry list of maintenance issues that…
- G0095 none -> pos — Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything…

### sonnet: type lived_experience -> generic (1)
- G0018 — People can get into anywhere if they really want. For example: the almost 2 million migrants entering the country via southern border or…

### sonnet: missed safety_security (1)
- G0018 neg -> none — People can get into anywhere if they really want. For example: the almost 2 million migrants entering the country via southern border or…

### sonnet: missed unit_facilities (1)
- G0025 neg -> none — Our experience has been pretty good at Canyon Creek. There have a number of maintenance issues due to the apartments being a little older,…

### sonnet: extra location (1)
- G0031 none -> pos — I really enjoy living at the 704 and have always felt super safe with all of the security within the building. We moved here in June 2022…

### sonnet: staff_management flipped (1)
- G0033 pos -> neg — I'm all over the place with this place. After a harrowing property ownership change, I was put in touch with the nicest agent ever.…

### sonnet: missed location (1)
- G0049 pos -> none — Super unhappy with the management. It takes multiple calls & emails to follow up with them. To add to their delayed responses, the team…

### sonnet: type staff_shoutout -> prospective (1)
- G0055 — Grace did an amazing job of "onboarding" into the community. She is thorough, thoughtful and very responsive.

### sonnet: missed staff_management (1)
- G0060 neg -> none — this apartment complex sucks. the only good thing is the prices. we have had a roaches problem and have had multiple tickets in asking for…

### sonnet: extra unit_building (1)
- G0060 none -> neg — this apartment complex sucks. the only good thing is the prices. we have had a roaches problem and have had multiple tickets in asking for…

### sonnet: extra amenities (1)
- G0071 none -> neg — I have been a resident of the Bell since June and have had nothing but problems. First, I had a laundry list of maintenance issues that…

### sonnet: missed pests_mold (1)
- G0076 neg -> none — You pay a lot for very little. These are old apartments and there is something they will take away. They have Valet Trash but pickup is…

### sonnet: type staff_shoutout -> lived_experience (1)
- G0094 — The residents are always so friendly and Darcy the manger is the BEST!!!

# p3 → p5

All four runs scored against the **current** gold (commit fc1086e, after the 7 + 4 gold fixes), so p3 numbers here
differ from the original p3 report, which used the gold before those fixes.

| run | type acc | mean topic macro F1 | weighted type acc | weighted topic F1 |
|---|---|---|---|---|
| haiku p3 | 0.950 | 0.945 | 0.942 | 0.953 |
| haiku p5 | 0.950 | 0.949 | 0.928 | 0.952 |
| sonnet p3 | 0.980 | 0.957 | 0.980 | 0.961 |
| sonnet p5 | 0.970 | 0.964 | 0.963 | 0.966 |

Per-topic macro F1 (unweighted):

| topic | haiku p3 | haiku p5 | sonnet p3 | sonnet p5 |
|---|---|---|---|---|
| maintenance_repairs | 0.97 | 0.97 | 0.99 | 1.00 |
| unit_facilities | 0.91 | 0.90 | 0.89 | 0.89 |
| elevators_access | 0.98 | 1.00 | 0.98 | 1.00 |
| pests_mold | 1.00 | 0.98 | 1.00 | 0.98 |
| noise | 1.00 | 1.00 | 1.00 | 1.00 |
| cleanliness | 0.96 | 1.00 | 0.98 | 1.00 |
| safety_security | 0.99 | 0.99 | 0.99 | 0.99 |
| parking | 0.97 | 1.00 | 1.00 | 1.00 |
| staff_management | 0.97 | 1.00 | 0.96 | 0.98 |
| leasing_process | 0.87 | 0.88 | 0.86 | 0.87 |
| fees_deposit | 0.98 | 0.95 | 0.86 | 0.89 |
| amenities | 0.91 | 0.93 | 0.98 | 0.98 |
| unit_building | 0.91 | 0.87 | 0.93 | 0.94 |
| location | 0.81 | 0.82 | 0.99 | 0.97 |

## haiku: wrong cells 35 (p3) → 32 (p5); 14 improved, 11 regressed

Improved:
- G0009 unit_building: neg → none (gold none)
- G0030 leasing_process: none → pos (gold pos)
- G0031 location: pos → none (gold none)
- G0038 cleanliness: neg → none (gold none)
- G0043 amenities: none → pos (gold pos)
- G0049 parking: none → neg (gold neg)
- G0050 unit_building: neg → none (gold none)
- G0063 elevators_access: none → neg (gold neg)
- G0063 review_type: generic → lived_experience (gold lived_experience)
- G0066 fees_deposit: none → neg (gold neg)
- G0071 cleanliness: none → neg (gold neg)
- G0076 staff_management: pos → neg (gold neg)
- G0078 staff_management: neg → pos (gold pos)
- G0086 leasing_process: none → neg (gold neg)

Regressed:
- G0010 review_type: lived_experience → staff_shoutout (gold lived_experience)
- G0020 pests_mold: none → neg (gold none)
- G0020 unit_building: pos → none (gold pos)
- G0020 unit_facilities: none → neg (gold none)
- G0030 unit_building: none → pos (gold none)
- G0031 unit_building: none → pos (gold none)
- G0032 unit_building: none → neg (gold none)
- G0057 unit_building: none → neg (gold none)
- G0065 fees_deposit: pos → neg (gold pos)
- G0071 leasing_process: none → neg (gold none)
- G0078 leasing_process: neg → none (gold neg)

## sonnet: wrong cells 28 (p3) → 24 (p5); 12 improved, 8 regressed

Improved:
- G0021 elevators_access: none → neg (gold neg)
- G0028 amenities: pos → none (gold none)
- G0030 leasing_process: none → pos (gold pos)
- G0044 maintenance_repairs: pos → none (gold none)
- G0048 fees_deposit: neg → none (gold none)
- G0066 fees_deposit: none → neg (gold neg)
- G0071 cleanliness: none → neg (gold neg)
- G0076 leasing_process: none → neg (gold neg)
- G0076 staff_management: pos → neg (gold neg)
- G0077 unit_building: pos → none (gold none)
- G0078 staff_management: neg → pos (gold pos)
- G0086 leasing_process: none → neg (gold neg)

Regressed:
- G0031 location: none → pos (gold none)
- G0055 leasing_process: none → pos (gold none)
- G0055 review_type: staff_shoutout → prospective (gold staff_shoutout)
- G0060 staff_management: neg → none (gold neg)
- G0071 amenities: none → neg (gold none)
- G0071 leasing_process: none → neg (gold none)
- G0076 pests_mold: neg → none (gold neg)
- G0078 leasing_process: neg → none (gold neg)

# Both models agree against gold (p5)

14 cells where Haiku p5 and Sonnet p5 give the same label and it differs from gold.

| sample_id | field | gold | both models | review (start) |
|---|---|---|---|---|
| G0018 | review_type | lived_experience | generic | People can get into anywhere if they really want. For example: the almost 2 million migrants entering the country via southern border or… |
| G0018 | safety_security | neg | none | People can get into anywhere if they really want. For example: the almost 2 million migrants entering the country via southern border or… |
| G0020 | unit_building | pos | none | The apartment staff here is top-notch! Always courteous and helpful with questions and help requests. I have been here approx. 6 months and… |
| G0049 | location | pos | none | Super unhappy with the management. It takes multiple calls & emails to follow up with them. To add to their delayed responses, the team… |
| G0055 | leasing_process | none | pos | Grace did an amazing job of "onboarding" into the community. She is thorough, thoughtful and very responsive. |
| G0055 | review_type | staff_shoutout | prospective | Grace did an amazing job of "onboarding" into the community. She is thorough, thoughtful and very responsive. |
| G0060 | unit_building | none | neg | this apartment complex sucks. the only good thing is the prices. we have had a roaches problem and have had multiple tickets in asking for… |
| G0065 | fees_deposit | pos | neg | I lived here for about 3 years before the ceiling literally collapsed and the apartments refused to fix it. For context, the roof had been… |
| G0071 | leasing_process | none | neg | I have been a resident of the Bell since June and have had nothing but problems. First, I had a laundry list of maintenance issues that… |
| G0071 | unit_facilities | none | neg | I have been a resident of the Bell since June and have had nothing but problems. First, I had a laundry list of maintenance issues that… |
| G0078 | leasing_process | neg | none | I only lived here a year but I loved it, apartment was a great size and I loved how updated the appliances and counters, etc were.… |
| G0095 | leasing_process | neg | none | Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything… |
| G0095 | unit_building | neg | none | Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything… |
| G0095 | unit_facilities | none | pos | Booking an apartment as a hotel room is a choice I do not regret. It is way more convenient than an actual hotel room. They have everything… |

# Cost

Actual p5 dev runs (100 reviews each, from the cached usage records):

| model | total | per review | input | cache write | cache read | output (tokens per review) |
|---|---|---|---|---|---|---|
| haiku | $0.0309 | $0.00031 | 185 | 80 | 7961 | 401 |
| sonnet | $0.2780 | $0.00278 | 185 | 80 | 7961 | 141 |

Projection method: start from the measured p5 dev cost per review (system prompt read from cache, plus the actual output length),
then adjust the review input tokens for text length (dev 89 words, test 104, train pool 106 words on average,
about 1.7 tokens per word), multiply by the number of reviews, and add 10% for retries, cache misses and longer outputs.

| model | per pool review | (a) train pool 14,863 | (b) test 400 | dev spent so far (p3 + p5) | (c) total a + b + dev |
|---|---|---|---|---|---|
| haiku | $0.00031 | $5.09 | $0.14 | $0.064 | $5.29 |
| sonnet | $0.00283 | $46.31 | $1.24 | $0.550 | $48.10 |

The Message Batches API halves token prices, so (a) and (b) would cost about half of the above when run as a batch (not tried yet).
