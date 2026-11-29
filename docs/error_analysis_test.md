# Error analysis: DeBERTa on the 400 test reviews

Review texts are left out of this repo copy; the version with text excerpts is in the Drive handover folder (`error_analysis_test_with_text.md`).

Model `review_classifier_v1` (DeBERTa-v3-base, trained on 14,863 Haiku p6 labels). Test results are in `docs/eval_test.md`: review type accuracy 0.902, mean topic macro F1 0.769 (weighted 0.858 / 0.802). Haiku on the same reviews: 0.910 / 0.896. Baseline: 0.820 / 0.623.

208 of 400 reviews have at least one wrong field (453 wrong fields out of 6,000). 34% of the wrong fields are the same mistake Haiku makes, so they come from the training labels.

Caveat: the test gold was pre-labeled by an LLM and then reviewed by a person, so scores of the LLM and of DeBERTa may be somewhat optimistic.

## A. Tour or agent praise: gold `prospective`, model `staff_shoutout` (17 of 39 type errors)

The guideline example "Thanks Sarah for the great tour!" is `staff_shoutout`, but the test gold labels most tour-praise reviews `prospective` + `leasing_process = pos`. The model follows the guideline example, so many of these are gold/guideline inconsistencies rather than model mistakes. We did not change the gold after seeing test results.

| sample | stars | wrong fields (gold -> predicted) |
|---|---|---|
| G0269 | 5 | review_type: prospective -> staff_shoutout, leasing_process: pos -> none |
| G0300 | 5 | review_type: prospective -> staff_shoutout, leasing_process: pos -> none |
| G0407 | 5 | review_type: prospective -> staff_shoutout, leasing_process: pos -> none |
| G0480 | 5 | review_type: prospective -> staff_shoutout, leasing_process: pos -> none |
| G0346 | 5 | review_type: prospective -> staff_shoutout, leasing_process: pos -> none |

## B. Long reviews cut at 256 tokens (60 reviews > 1,100 characters)

Long reviews average 3.5 topic errors each versus 0.6 for the rest, and 51 of the 117 missed topics are in long reviews. Topics mentioned late in the text are never seen by the model.

| sample | stars | wrong fields (gold -> predicted) |
|---|---|---|
| G0349 | 3 | maintenance_repairs: pos -> neg, elevators_access: none -> neg, pests_mold: neg -> none, cleanliness: none -> neg, staff_management: pos -> neg, fees_deposit: none -> neg, amenities: pos -> neg |
| G0256 | 1 | elevators_access: none -> neg, noise: none -> neg, safety_security: none -> neg, leasing_process: none -> neg |
| G0301 | 1 | elevators_access: none -> neg, fees_deposit: none -> neg, location: pos -> none |
| G0233 | 1 | maintenance_repairs: none -> neg, unit_building: none -> neg |
| G0299 | 3 | safety_security: pos -> none, parking: none -> pos, fees_deposit: none -> neg |

## C. Over-labeling angry 1★ reviews (extra topics: 253 extra vs 117 missed)

In strongly negative reviews the model adds plausible complaints the text does not make (elevators, fees, building). The tuned thresholds favour recall, which makes this worse.

| sample | stars | wrong fields (gold -> predicted) |
|---|---|---|
| G0126 | 1 | unit_building: none -> neg |
| G0105 | 1 | elevators_access: none -> neg, staff_management: pos -> neg, unit_building: none -> neg, location: none -> pos |
| G0219 | 2 | maintenance_repairs: none -> neg, elevators_access: none -> neg |
| G0320 | 2 | fees_deposit: none -> neg |
| G0409 | 1 | pests_mold: none -> neg |

## D. Praise-plus-complaint and resolved issues

Rule 2 (praise and complaint on one topic → `neg`) and the "follow the final state" rule are hard: the model flips direction or labels a problem that the author says is solved.

| sample | stars | wrong fields (gold -> predicted) |
|---|---|---|
| G0416 | 2 | maintenance_repairs: pos -> neg |
| G0307 | 4 | staff_management: neg -> pos |
| G0194 | 4 | safety_security: none -> neg |
| G0354 | 4 | staff_management: none -> neg, leasing_process: neg -> none |

## E. Type boundary for staff-only reviews from residents

Short staff praise that also says the author lives there should be `lived_experience`; the model often calls it `staff_shoutout`.

| sample | stars | wrong fields (gold -> predicted) |
|---|---|---|
| G0371 | 5 | review_type: lived_experience -> staff_shoutout |
| G0402 | 5 | review_type: lived_experience -> staff_shoutout, leasing_process: pos -> none |
| G0146 | 1 | review_type: staff_shoutout -> prospective, leasing_process: none -> neg |

## F. Topic boundaries (maintenance vs staff, safety vs location, fees vs value)

Small wording cues decide the topic; the model picks the neighbouring one.

| sample | stars | wrong fields (gold -> predicted) |
|---|---|---|
| G0457 | 5 | maintenance_repairs: pos -> none |
| G0387 | 1 | maintenance_repairs: neg -> none |
| G0150 | 1 | safety_security: none -> neg, location: none -> neg |
| G0465 | 3 | fees_deposit: none -> neg |

## Small classes

Some per-topic F1 values rest on very few gold examples and should not be over-read: `location = neg` (5), `elevators_access = pos` (3), `parking = pos` (4), `pests_mold = pos` (2), `unit_facilities = pos` (7), `fees_deposit = pos` (11).

## What would help most

1. Decide the tour-praise rule (shoutout or prospective) and apply it the same way in the guideline, the gold and the prompt.
2. Handle long reviews: max length 512, or split long reviews into chunks and merge the topic predictions.
3. Raise the per-topic thresholds for `neg` on 1★ reviews, or tune them on a held-out set that is not the validation split used for model selection.
