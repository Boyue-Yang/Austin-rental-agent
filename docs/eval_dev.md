# Evaluation on the gold dev split

100 labeled gold reviews (gold_v1_labels.csv).

| system | type acc | type macro F1 | mean topic macro F1 | weighted type acc | weighted topic F1 | violations |
|---|---|---|---|---|---|---|
| baseline | 0.900 | 0.773 | 0.719 | 0.896 | 0.718 | 0.0% |
| llm | 0.960 | 0.842 | 0.953 | 0.961 | 0.960 | 0.0% |
| deberta | 0.960 | 0.914 | 0.839 | 0.945 | 0.840 | 0.0% |

## baseline

Predictions: `/Users/yefangyuan/Downloads/Austin Rental Agent/Austin_housing/data/processed/predictions/baseline_dev.csv`; rule violations 0.0%; missing 0

### Unweighted

n = 100; review type accuracy **0.900**, macro F1 0.773; mean topic macro F1 **0.719**

Review type confusion (rows = gold, columns = predicted):

| gold \ pred | lived_experience | prospective | staff_shoutout | generic |
|---|---|---|---|---|
| lived_experience | 75 | 2 | 3 | 4 |
| prospective | 0 | 6 | 0 | 0 |
| staff_shoutout | 0 | 1 | 6 | 0 |
| generic | 0 | 0 | 0 | 3 |

| topic | pos F1 | pos P | pos R | n pos | neg F1 | neg P | neg R | n neg | macro F1 |
|---|---|---|---|---|---|---|---|---|---|
| maintenance_repairs | 0.83 | 0.83 | 0.83 | 18 | 0.81 | 0.75 | 0.88 | 17 | 0.82 |
| unit_facilities | 0.40 | 0.50 | 0.33 | 3 | 0.81 | 0.85 | 0.79 | 14 | 0.61 |
| elevators_access | 0.00 | 0.00 | 0.00 | 1 | 0.93 | 0.87 | 1.00 | 13 | 0.46 |
| pests_mold | 0.00 | 0.00 | 0.00 | 1 | 0.90 | 0.93 | 0.87 | 15 | 0.45 |
| noise | 0.86 | 1.00 | 0.75 | 4 | 0.78 | 0.70 | 0.88 | 8 | 0.82 |
| cleanliness | 0.89 | 1.00 | 0.80 | 5 | 0.86 | 0.80 | 0.92 | 13 | 0.87 |
| safety_security | 0.67 | 0.67 | 0.67 | 3 | 0.80 | 0.82 | 0.78 | 18 | 0.73 |
| parking | 0.67 | 1.00 | 0.50 | 2 | 0.67 | 0.75 | 0.60 | 10 | 0.67 |
| staff_management | 0.96 | 0.96 | 0.96 | 46 | 0.91 | 0.91 | 0.91 | 32 | 0.93 |
| leasing_process | 0.71 | 0.75 | 0.67 | 9 | 0.69 | 0.77 | 0.62 | 16 | 0.70 |
| fees_deposit | 0.62 | 0.67 | 0.57 | 7 | 0.77 | 0.68 | 0.88 | 17 | 0.69 |
| amenities | 0.69 | 0.69 | 0.69 | 13 | 0.88 | 0.79 | 1.00 | 11 | 0.79 |
| unit_building | 0.76 | 0.76 | 0.76 | 17 | 0.80 | 0.67 | 1.00 | 12 | 0.78 |
| location | 0.83 | 0.83 | 0.83 | 18 | 0.67 | 0.50 | 1.00 | 1 | 0.75 |

### Weighted by sampling weight

n = 100; review type accuracy **0.896**, macro F1 0.780; mean topic macro F1 **0.718**

Review type confusion (rows = gold, columns = predicted):

| gold \ pred | lived_experience | prospective | staff_shoutout | generic |
|---|---|---|---|---|
| lived_experience | 6861.8 | 234.0 | 357.3 | 235.5 |
| prospective | 0 | 642.9 | 0 | 0 |
| staff_shoutout | 0 | 168.8 | 909.4 | 0 |
| generic | 0 | 0 | 0 | 208.2 |

| topic | pos F1 | pos P | pos R | n pos | neg F1 | neg P | neg R | n neg | macro F1 |
|---|---|---|---|---|---|---|---|---|---|
| maintenance_repairs | 0.81 | 0.79 | 0.84 | 18 | 0.82 | 0.77 | 0.87 | 17 | 0.81 |
| unit_facilities | 0.28 | 0.19 | 0.50 | 3 | 0.86 | 0.89 | 0.84 | 14 | 0.57 |
| elevators_access | 0.00 | 0.00 | 0.00 | 1 | 0.93 | 0.86 | 1.00 | 13 | 0.46 |
| pests_mold | 0.00 | 0.00 | 0.00 | 1 | 0.91 | 0.92 | 0.91 | 15 | 0.46 |
| noise | 0.97 | 1.00 | 0.95 | 4 | 0.81 | 0.71 | 0.94 | 8 | 0.89 |
| cleanliness | 0.89 | 1.00 | 0.80 | 5 | 0.83 | 0.77 | 0.91 | 13 | 0.86 |
| safety_security | 0.76 | 0.89 | 0.67 | 3 | 0.85 | 0.84 | 0.85 | 18 | 0.81 |
| parking | 0.32 | 1.00 | 0.19 | 2 | 0.66 | 0.73 | 0.60 | 10 | 0.49 |
| staff_management | 0.98 | 0.99 | 0.97 | 46 | 0.91 | 0.91 | 0.91 | 32 | 0.94 |
| leasing_process | 0.74 | 0.83 | 0.67 | 9 | 0.75 | 0.79 | 0.71 | 16 | 0.74 |
| fees_deposit | 0.61 | 0.66 | 0.57 | 7 | 0.81 | 0.72 | 0.94 | 17 | 0.71 |
| amenities | 0.70 | 0.73 | 0.67 | 13 | 0.87 | 0.78 | 1.00 | 11 | 0.79 |
| unit_building | 0.83 | 0.83 | 0.83 | 17 | 0.69 | 0.53 | 1.00 | 12 | 0.76 |
| location | 0.85 | 0.78 | 0.93 | 18 | 0.67 | 0.50 | 1.00 | 1 | 0.76 |

## llm

Predictions: `/Users/yefangyuan/Downloads/Austin Rental Agent/Austin_housing/data/processed/predictions/llm_claude-haiku-5-5_dev_v1.2-p6.csv`; rule violations 0.0%; missing 0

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

## deberta

Predictions: `/Users/yefangyuan/Downloads/Austin Rental Agent/Austin_housing/data/processed/predictions/deberta_dev.csv`; rule violations 0.0%; missing 0

### Unweighted

n = 100; review type accuracy **0.960**, macro F1 0.914; mean topic macro F1 **0.839**

Review type confusion (rows = gold, columns = predicted):

| gold \ pred | lived_experience | prospective | staff_shoutout | generic |
|---|---|---|---|---|
| lived_experience | 81 | 0 | 3 | 0 |
| prospective | 0 | 6 | 0 | 0 |
| staff_shoutout | 0 | 1 | 6 | 0 |
| generic | 0 | 0 | 0 | 3 |

| topic | pos F1 | pos P | pos R | n pos | neg F1 | neg P | neg R | n neg | macro F1 |
|---|---|---|---|---|---|---|---|---|---|
| maintenance_repairs | 0.95 | 0.90 | 1.00 | 18 | 0.94 | 0.89 | 1.00 | 17 | 0.95 |
| unit_facilities | 0.33 | 0.33 | 0.33 | 3 | 0.77 | 0.83 | 0.71 | 14 | 0.55 |
| elevators_access | 0.67 | 0.50 | 1.00 | 1 | 0.83 | 0.75 | 0.92 | 13 | 0.75 |
| pests_mold | 1.00 | 1.00 | 1.00 | 1 | 0.93 | 1.00 | 0.87 | 15 | 0.96 |
| noise | 0.86 | 1.00 | 0.75 | 4 | 0.75 | 0.75 | 0.75 | 8 | 0.80 |
| cleanliness | 1.00 | 1.00 | 1.00 | 5 | 0.85 | 0.85 | 0.85 | 13 | 0.92 |
| safety_security | 0.86 | 0.75 | 1.00 | 3 | 0.86 | 0.88 | 0.83 | 18 | 0.86 |
| parking | 1.00 | 1.00 | 1.00 | 2 | 1.00 | 1.00 | 1.00 | 10 | 1.00 |
| staff_management | 0.98 | 0.98 | 0.98 | 46 | 0.95 | 0.94 | 0.97 | 32 | 0.97 |
| leasing_process | 0.78 | 0.78 | 0.78 | 9 | 0.62 | 0.80 | 0.50 | 16 | 0.70 |
| fees_deposit | 0.77 | 0.83 | 0.71 | 7 | 0.85 | 0.74 | 1.00 | 17 | 0.81 |
| amenities | 0.92 | 0.92 | 0.92 | 13 | 0.91 | 0.91 | 0.91 | 11 | 0.92 |
| unit_building | 0.94 | 0.94 | 0.94 | 17 | 0.77 | 0.71 | 0.83 | 12 | 0.86 |
| location | 0.91 | 0.94 | 0.89 | 18 | 0.50 | 0.33 | 1.00 | 1 | 0.71 |

### Weighted by sampling weight

n = 100; review type accuracy **0.945**, macro F1 0.909; mean topic macro F1 **0.840**

Review type confusion (rows = gold, columns = predicted):

| gold \ pred | lived_experience | prospective | staff_shoutout | generic |
|---|---|---|---|---|
| lived_experience | 7331.4 | 0 | 357.3 | 0 |
| prospective | 0 | 642.9 | 0 | 0 |
| staff_shoutout | 0 | 168.8 | 909.4 | 0 |
| generic | 0 | 0 | 0 | 208.2 |

| topic | pos F1 | pos P | pos R | n pos | neg F1 | neg P | neg R | n neg | macro F1 |
|---|---|---|---|---|---|---|---|---|---|
| maintenance_repairs | 0.93 | 0.87 | 1.00 | 18 | 0.95 | 0.91 | 1.00 | 17 | 0.94 |
| unit_facilities | 0.24 | 0.16 | 0.50 | 3 | 0.69 | 0.74 | 0.65 | 14 | 0.47 |
| elevators_access | 0.89 | 0.81 | 1.00 | 1 | 0.85 | 0.80 | 0.92 | 13 | 0.87 |
| pests_mold | 1.00 | 1.00 | 1.00 | 1 | 0.91 | 1.00 | 0.84 | 15 | 0.96 |
| noise | 0.73 | 1.00 | 0.58 | 4 | 0.73 | 0.71 | 0.74 | 8 | 0.73 |
| cleanliness | 1.00 | 1.00 | 1.00 | 5 | 0.84 | 0.86 | 0.82 | 13 | 0.92 |
| safety_security | 0.96 | 0.93 | 1.00 | 3 | 0.86 | 0.89 | 0.83 | 18 | 0.91 |
| parking | 1.00 | 1.00 | 1.00 | 2 | 1.00 | 1.00 | 1.00 | 10 | 1.00 |
| staff_management | 0.99 | 1.00 | 0.99 | 46 | 0.94 | 0.93 | 0.96 | 32 | 0.97 |
| leasing_process | 0.81 | 0.85 | 0.78 | 9 | 0.63 | 0.83 | 0.50 | 16 | 0.72 |
| fees_deposit | 0.79 | 0.77 | 0.81 | 7 | 0.86 | 0.76 | 1.00 | 17 | 0.83 |
| amenities | 0.94 | 0.91 | 0.98 | 13 | 0.91 | 0.93 | 0.89 | 11 | 0.92 |
| unit_building | 0.95 | 0.98 | 0.93 | 17 | 0.69 | 0.61 | 0.79 | 12 | 0.82 |
| location | 0.91 | 0.89 | 0.93 | 18 | 0.50 | 0.33 | 1.00 | 1 | 0.71 |
