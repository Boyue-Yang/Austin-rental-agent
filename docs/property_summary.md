# property_summary: data dictionary

One row per property (710 rows), built by `python -m src.db.build_property_summary` from the source tables. It is a
derived table, dropped and rebuilt on every run; the source data is frozen (prices are one snapshot from
2026-11-27). The agent searches and compares properties here, then looks up details (floor plans, fee items,
reviews) by `place_id`.

**NULL means "no data"**, never "no" or zero. Coverage below is the share of the 710 rows that are not NULL.

## Identity and location

| Column | Meaning | Coverage |
|---|---|---|
| `property_id` | Short stable ID (`P001`-`P710`, in `place_id` order) used by the agent tools and the UI | 100% |
| `place_id` | Google Maps place ID, primary key; joins every other table | 100% |
| `name`, `address`, `postal_code`, `lat`, `lng`, `website`, `phone` | From Google Maps | 100% |
| `status`, `is_operational` | Google business status; 708 operational (Grace Woods closed, University Towers closed temporarily) | 100% |
| `ac_listing_id`, `ac_url` | apartments.com listing | 82% |
| `ut_tower_dist_mi` | Straight-line miles to the UT Tower (Main Building). Not a walking distance: streets add 20-40% | 100% |
| `walk_min_tower`, `bike_min_tower` | Minutes to the UT Tower along the OpenStreetMap street network (walk 4.8 km/h, bike 16 km/h; no traffic lights or hills) | 100% |
| `transit_min_tower` | Minutes by bus to the UT Tower (Google Routes API, weekday 8:30 departure, includes walking to stops). NULL = Google found no transit route (10 properties in the western hills and the far edges of the city) | 99% |
| `walk_min_nearest_campus`, `bike_min_nearest_campus`, `transit_min_nearest_campus` | The same, to the nearest of the seven campus points | 99-100% |

Times to each campus point (Tower, EER engineering, Gates Dell Complex, PCL, Dell Medical School, Moody College,
School of Law) are in the table `commute_times` (`place_id`, `destination`, `mode`, `minutes`): use it when the user
names a building.

## Reviews

| Column | Meaning | Coverage |
|---|---|---|
| `google_rating`, `google_review_count` | Google Maps rating and number of ratings (including ratings without text) | 100% |
| `google_text_reviews`, `last_review_date` | Google reviews with text in our database (2022 onward), latest date | 97% |
| `n_lived_reviews` | Reviews classified as lived experience (review_classifier_v2): the sample size of the topic rates | 96% have at least one |
| `{topic}_neg_rate`, `{topic}_pos_rate` | Share of lived-experience reviews that are negative / positive about the topic. 14 topics: `maintenance_repairs`, `unit_facilities`, `elevators_access`, `pests_mold`, `noise`, `cleanliness`, `safety_security`, `parking`, `staff_management`, `leasing_process`, `fees_deposit`, `amenities`, `unit_building`, `location` | 96% |
| `topic_model_version` | `review_classifier_v2` | 100% |
| `ar_rating`, `ar_review_count` | ApartmentRatings overall rating (1-5) and review count | 47% |
| `ar_maintenance`, `ar_noise`, `ar_safety`, `ar_office_staff`, `ar_grounds`, `ar_neighborhood` | ApartmentRatings aspect averages (1-5, higher is better; `ar_noise` high = quiet) | 46-47% |
| `ar_recommend_share` | Share of ApartmentRatings reviewers who recommend the property | 23% |

Topic rates with `n_lived_reviews` below about 10 are noisy: say so, and do not rank such properties first.
The classifier is approximate (topic macro F1 about 0.80 against human labels): use rates to compare properties,
and quote review text as evidence.

## Prices (one snapshot)

| Column | Meaning | Coverage |
|---|---|---|
| `price_source`, `price_snapshot_date` | `apartments_com` (2026-11-27) or `apartmentratings` (2026-11-19 to 25, fallback) | 78% |
| `rent_min_any` | Lowest listed rent of any floor plan | 78% |
| `rent_min_studio` / `rent_max_studio` | Monthly rent range of studios | 32% |
| `rent_min_1b` / `rent_max_1b`, `rent_min_2b` / `rent_max_2b` | 1- and 2-bedroom rent ranges | 69% each |
| `rent_min_3b` / `rent_max_3b`, `rent_min_4b_plus` / `rent_max_4b_plus` | 3- and 4+-bedroom rent ranges | 23%, 8% |
| `rent_per_bed` | 1 = student property: rents are usually **per bed**, not per unit; never compare them with whole-unit rents | 77% |
| `available_units`, `earliest_available` | Units listed as available and the earliest move-in date, at the snapshot | 77%, 64% |

A missing bedroom column usually means the property has no such floor plan, not that the price is unknown.

## Fees (apartments.com, paid listings only)

| Column | Meaning | Coverage |
|---|---|---|
| `fees_listed` | 1 = the listing has a fee breakdown | 50% |
| `required_monthly_fixed` | Sum of required monthly fees with a fixed amount (trash, amenity, pest control, admin...) | 34% |
| `has_variable_utilities` | 1 = some required utilities are billed by usage (submetered water, electric), not included above | 34% |
| `parking_fee_monthly_min` | Cheapest monthly parking option | 22% |
| `pet_rent_monthly_min`, `pet_one_time_total` | Monthly pet rent; one-time pet fees (first animal group, usually dogs) | 35%, 41% |

Estimated monthly cost = rent + `required_monthly_fixed` + usage-based utilities (unknown amount).

## Amenities and policies (apartments.com amenity list)

| Column | Meaning | Coverage |
|---|---|---|
| `has_in_unit_wd`, `has_gym`, `has_pool`, `furnished`, `individual_leases`, `roommate_matching`, `shuttle_to_campus` | 1 = listed; 0 = the amenity list does not mention it (probably absent, not confirmed); NULL = no amenity list | 81% |
| `pets_allowed` | 1 = pet fees or pet amenities listed; NULL otherwise (never 0: a missing mention is not a policy) | 60% |
| `lease_terms` | Text such as "3 - 15 Month Leases" | 30% |

## Building

| Column | Meaning | Coverage |
|---|---|---|
| `year_built`, `stories`, `total_units` | From apartments.com paid listings | 52% |
| `management_company` | apartments.com, else ApartmentRatings | 57% |
| `walk_score`, `transit_score`, `bike_score` | Walk Score indices (0-100): walking access to daily needs, transit service, bikeability. About the neighborhood, not about UT | 81% |
| `sound_score` | HowLoud noise index (0-100, higher = quieter) | 69% |

## Flags

| Column | Meaning | Coverage |
|---|---|---|
| `is_student` | apartments.com "Student" specialty | 82% |
| `is_senior` | Senior community (apartments.com flag or a name such as "55+"); 11 properties. Never recommend to students | 100% |
| `is_income_restricted` | Income-restricted units; tell the user about eligibility rules | 82% |

`built_at` records when the table was built.
