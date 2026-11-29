# Evaluation on the gold test split

400 labeled gold reviews (gold_v1_labels.csv).

| system | type acc | type macro F1 | mean topic macro F1 | weighted type acc | weighted topic F1 | violations |
|---|---|---|---|---|---|---|
| baseline | 0.820 | 0.659 | 0.623 | 0.759 | 0.647 | 0.0% |
| llm | 0.910 | 0.812 | 0.896 | 0.869 | 0.909 | 0.0% |
| deberta | 0.902 | 0.821 | 0.769 | 0.858 | 0.802 | 0.0% |

## baseline

Predictions: `/Users/yefangyuan/Downloads/Austin Rental Agent/Austin_housing/data/processed/predictions/baseline_test.csv`; rule violations 0.0%; missing 0

### Unweighted

n = 400; review type accuracy **0.820**, macro F1 0.659; mean topic macro F1 **0.623**

Review type confusion (rows = gold, columns = predicted):

| gold \ pred | lived_experience | prospective | staff_shoutout | generic |
|---|---|---|---|---|
| lived_experience | 261 | 7 | 18 | 10 |
| prospective | 7 | 30 | 19 | 0 |
| staff_shoutout | 2 | 1 | 27 | 2 |
| generic | 5 | 0 | 1 | 10 |

| topic | pos F1 | pos P | pos R | n pos | neg F1 | neg P | neg R | n neg | macro F1 |
|---|---|---|---|---|---|---|---|---|---|
| maintenance_repairs | 0.70 | 0.76 | 0.65 | 52 | 0.69 | 0.59 | 0.84 | 69 | 0.70 |
| unit_facilities | 0.44 | 1.00 | 0.29 | 7 | 0.81 | 0.72 | 0.92 | 71 | 0.63 |
| elevators_access | 0.00 | 0.00 | 0.00 | 3 | 0.74 | 0.60 | 0.98 | 44 | 0.37 |
| pests_mold | 0.00 | 0.00 | 0.00 | 2 | 0.74 | 0.75 | 0.72 | 58 | 0.37 |
| noise | 0.79 | 0.85 | 0.73 | 15 | 0.81 | 0.79 | 0.84 | 49 | 0.80 |
| cleanliness | 0.70 | 0.70 | 0.70 | 10 | 0.76 | 0.71 | 0.82 | 56 | 0.73 |
| safety_security | 0.40 | 0.67 | 0.29 | 14 | 0.79 | 0.71 | 0.88 | 59 | 0.59 |
| parking | 0.33 | 0.50 | 0.25 | 4 | 0.71 | 0.63 | 0.80 | 41 | 0.52 |
| staff_management | 0.89 | 0.91 | 0.87 | 179 | 0.74 | 0.67 | 0.84 | 110 | 0.81 |
| leasing_process | 0.71 | 0.86 | 0.60 | 53 | 0.71 | 0.67 | 0.76 | 55 | 0.71 |
| fees_deposit | 0.48 | 0.50 | 0.45 | 11 | 0.80 | 0.70 | 0.91 | 81 | 0.64 |
| amenities | 0.71 | 0.84 | 0.62 | 52 | 0.60 | 0.51 | 0.73 | 41 | 0.66 |
| unit_building | 0.70 | 0.63 | 0.78 | 49 | 0.55 | 0.42 | 0.77 | 43 | 0.62 |
| location | 0.80 | 0.81 | 0.80 | 64 | 0.36 | 0.33 | 0.40 | 5 | 0.58 |

### Weighted by sampling weight

n = 400; review type accuracy **0.759**, macro F1 0.671; mean topic macro F1 **0.647**

Review type confusion (rows = gold, columns = predicted):

| gold \ pred | lived_experience | prospective | staff_shoutout | generic |
|---|---|---|---|---|
| lived_experience | 19030.2 | 903.8 | 2424.8 | 982.1 |
| prospective | 791.5 | 4579.7 | 2950.1 | 0 |
| staff_shoutout | 130.4 | 168.8 | 4351.3 | 234.0 |
| generic | 508.0 | 0 | 168.8 | 1248.6 |

| topic | pos F1 | pos P | pos R | n pos | neg F1 | neg P | neg R | n neg | macro F1 |
|---|---|---|---|---|---|---|---|---|---|
| maintenance_repairs | 0.73 | 0.84 | 0.64 | 52 | 0.71 | 0.60 | 0.86 | 69 | 0.72 |
| unit_facilities | 0.33 | 1.00 | 0.19 | 7 | 0.83 | 0.76 | 0.92 | 71 | 0.58 |
| elevators_access | 0.00 | 0.00 | 0.00 | 3 | 0.71 | 0.55 | 0.98 | 44 | 0.35 |
| pests_mold | 0.00 | 0.00 | 0.00 | 2 | 0.76 | 0.77 | 0.75 | 58 | 0.38 |
| noise | 0.94 | 0.97 | 0.91 | 15 | 0.83 | 0.84 | 0.82 | 49 | 0.88 |
| cleanliness | 0.80 | 0.70 | 0.93 | 10 | 0.74 | 0.68 | 0.82 | 56 | 0.77 |
| safety_security | 0.63 | 0.92 | 0.47 | 14 | 0.77 | 0.70 | 0.86 | 59 | 0.70 |
| parking | 0.23 | 0.50 | 0.15 | 4 | 0.74 | 0.68 | 0.82 | 41 | 0.49 |
| staff_management | 0.94 | 0.95 | 0.92 | 179 | 0.75 | 0.66 | 0.85 | 110 | 0.84 |
| leasing_process | 0.72 | 0.90 | 0.60 | 53 | 0.74 | 0.67 | 0.82 | 55 | 0.73 |
| fees_deposit | 0.49 | 0.67 | 0.39 | 11 | 0.81 | 0.72 | 0.93 | 81 | 0.65 |
| amenities | 0.77 | 0.86 | 0.69 | 52 | 0.63 | 0.54 | 0.75 | 41 | 0.70 |
| unit_building | 0.79 | 0.71 | 0.90 | 49 | 0.54 | 0.42 | 0.75 | 43 | 0.67 |
| location | 0.86 | 0.87 | 0.84 | 64 | 0.35 | 0.30 | 0.44 | 5 | 0.61 |

## llm

Predictions: `/Users/yefangyuan/Downloads/Austin Rental Agent/Austin_housing/data/processed/predictions/llm_claude-haiku-5-5_test.csv`; rule violations 0.0%; missing 0

### Unweighted

n = 400; review type accuracy **0.910**, macro F1 0.812; mean topic macro F1 **0.896**

Review type confusion (rows = gold, columns = predicted):

| gold \ pred | lived_experience | prospective | staff_shoutout | generic |
|---|---|---|---|---|
| lived_experience | 284 | 2 | 9 | 1 |
| prospective | 3 | 38 | 15 | 0 |
| staff_shoutout | 1 | 0 | 30 | 1 |
| generic | 3 | 1 | 0 | 12 |

| topic | pos F1 | pos P | pos R | n pos | neg F1 | neg P | neg R | n neg | macro F1 |
|---|---|---|---|---|---|---|---|---|---|
| maintenance_repairs | 0.95 | 1.00 | 0.90 | 52 | 0.89 | 0.84 | 0.96 | 69 | 0.92 |
| unit_facilities | 1.00 | 1.00 | 1.00 | 7 | 0.92 | 0.88 | 0.96 | 71 | 0.96 |
| elevators_access | 1.00 | 1.00 | 1.00 | 3 | 0.94 | 0.88 | 1.00 | 44 | 0.97 |
| pests_mold | 1.00 | 1.00 | 1.00 | 2 | 0.97 | 0.97 | 0.98 | 58 | 0.99 |
| noise | 0.89 | 1.00 | 0.80 | 15 | 0.92 | 0.89 | 0.96 | 49 | 0.91 |
| cleanliness | 0.91 | 0.83 | 1.00 | 10 | 0.95 | 0.90 | 1.00 | 56 | 0.93 |
| safety_security | 0.97 | 0.93 | 1.00 | 14 | 0.94 | 0.91 | 0.98 | 59 | 0.95 |
| parking | 0.80 | 0.67 | 1.00 | 4 | 0.90 | 0.90 | 0.90 | 41 | 0.85 |
| staff_management | 0.95 | 0.97 | 0.93 | 179 | 0.87 | 0.78 | 0.97 | 110 | 0.91 |
| leasing_process | 0.82 | 0.93 | 0.74 | 53 | 0.86 | 0.81 | 0.93 | 55 | 0.84 |
| fees_deposit | 0.83 | 0.77 | 0.91 | 11 | 0.90 | 0.84 | 0.98 | 81 | 0.87 |
| amenities | 0.91 | 0.94 | 0.88 | 52 | 0.87 | 0.78 | 0.98 | 41 | 0.89 |
| unit_building | 0.88 | 0.82 | 0.94 | 49 | 0.83 | 0.72 | 0.98 | 43 | 0.85 |
| location | 0.91 | 0.91 | 0.91 | 64 | 0.50 | 0.33 | 1.00 | 5 | 0.70 |

### Weighted by sampling weight

n = 400; review type accuracy **0.869**, macro F1 0.816; mean topic macro F1 **0.909**

Review type confusion (rows = gold, columns = predicted):

| gold \ pred | lived_experience | prospective | staff_shoutout | generic |
|---|---|---|---|---|
| lived_experience | 21581.3 | 208.8 | 1381.9 | 168.8 |
| prospective | 368.9 | 5697.9 | 2254.5 | 0 |
| staff_shoutout | 168.8 | 0 | 4546.9 | 168.8 |
| generic | 145.1 | 168.8 | 0 | 1611.5 |

| topic | pos F1 | pos P | pos R | n pos | neg F1 | neg P | neg R | n neg | macro F1 |
|---|---|---|---|---|---|---|---|---|---|
| maintenance_repairs | 0.94 | 1.00 | 0.89 | 52 | 0.90 | 0.85 | 0.96 | 69 | 0.92 |
| unit_facilities | 1.00 | 1.00 | 1.00 | 7 | 0.91 | 0.86 | 0.96 | 71 | 0.95 |
| elevators_access | 1.00 | 1.00 | 1.00 | 3 | 0.92 | 0.85 | 1.00 | 44 | 0.96 |
| pests_mold | 1.00 | 1.00 | 1.00 | 2 | 0.98 | 0.96 | 0.99 | 58 | 0.99 |
| noise | 0.97 | 1.00 | 0.94 | 15 | 0.94 | 0.91 | 0.97 | 49 | 0.95 |
| cleanliness | 0.88 | 0.79 | 1.00 | 10 | 0.95 | 0.90 | 1.00 | 56 | 0.91 |
| safety_security | 0.94 | 0.89 | 1.00 | 14 | 0.95 | 0.91 | 0.99 | 59 | 0.95 |
| parking | 0.93 | 0.87 | 1.00 | 4 | 0.91 | 0.91 | 0.90 | 41 | 0.92 |
| staff_management | 0.98 | 0.99 | 0.98 | 179 | 0.87 | 0.79 | 0.97 | 110 | 0.93 |
| leasing_process | 0.81 | 0.94 | 0.72 | 53 | 0.86 | 0.81 | 0.92 | 55 | 0.84 |
| fees_deposit | 0.96 | 0.93 | 0.98 | 11 | 0.92 | 0.88 | 0.97 | 81 | 0.94 |
| amenities | 0.94 | 0.95 | 0.93 | 52 | 0.89 | 0.83 | 0.97 | 41 | 0.92 |
| unit_building | 0.87 | 0.82 | 0.93 | 49 | 0.84 | 0.74 | 0.97 | 43 | 0.86 |
| location | 0.92 | 0.87 | 0.96 | 64 | 0.46 | 0.30 | 1.00 | 5 | 0.69 |

## deberta

Predictions: `/Users/yefangyuan/Downloads/Austin Rental Agent/Austin_housing/data/processed/predictions/deberta_test.csv`; rule violations 0.0%; missing 0

### Unweighted

n = 400; review type accuracy **0.902**, macro F1 0.821; mean topic macro F1 **0.769**

Review type confusion (rows = gold, columns = predicted):

| gold \ pred | lived_experience | prospective | staff_shoutout | generic |
|---|---|---|---|---|
| lived_experience | 284 | 5 | 7 | 0 |
| prospective | 7 | 32 | 17 | 0 |
| staff_shoutout | 0 | 1 | 30 | 1 |
| generic | 1 | 0 | 0 | 15 |

| topic | pos F1 | pos P | pos R | n pos | neg F1 | neg P | neg R | n neg | macro F1 |
|---|---|---|---|---|---|---|---|---|---|
| maintenance_repairs | 0.88 | 0.93 | 0.83 | 52 | 0.80 | 0.73 | 0.88 | 69 | 0.84 |
| unit_facilities | 0.78 | 0.64 | 1.00 | 7 | 0.86 | 0.91 | 0.82 | 71 | 0.82 |
| elevators_access | 0.22 | 0.17 | 0.33 | 3 | 0.82 | 0.71 | 0.95 | 44 | 0.52 |
| pests_mold | 1.00 | 1.00 | 1.00 | 2 | 0.83 | 0.81 | 0.86 | 58 | 0.92 |
| noise | 0.87 | 0.87 | 0.87 | 15 | 0.88 | 0.88 | 0.88 | 49 | 0.87 |
| cleanliness | 0.90 | 0.90 | 0.90 | 10 | 0.87 | 0.83 | 0.93 | 56 | 0.89 |
| safety_security | 0.75 | 0.90 | 0.64 | 14 | 0.85 | 0.82 | 0.90 | 59 | 0.80 |
| parking | 0.57 | 0.40 | 1.00 | 4 | 0.75 | 0.81 | 0.71 | 41 | 0.66 |
| staff_management | 0.95 | 0.97 | 0.94 | 179 | 0.84 | 0.75 | 0.95 | 110 | 0.90 |
| leasing_process | 0.82 | 0.93 | 0.74 | 53 | 0.79 | 0.80 | 0.78 | 55 | 0.81 |
| fees_deposit | 0.56 | 0.50 | 0.64 | 11 | 0.82 | 0.69 | 1.00 | 81 | 0.69 |
| amenities | 0.85 | 0.85 | 0.85 | 52 | 0.78 | 0.75 | 0.80 | 41 | 0.81 |
| unit_building | 0.85 | 0.76 | 0.96 | 49 | 0.65 | 0.54 | 0.81 | 43 | 0.75 |
| location | 0.84 | 0.80 | 0.89 | 64 | 0.15 | 0.12 | 0.20 | 5 | 0.50 |

### Weighted by sampling weight

n = 400; review type accuracy **0.858**, macro F1 0.820; mean topic macro F1 **0.802**

Review type confusion (rows = gold, columns = predicted):

| gold \ pred | lived_experience | prospective | staff_shoutout | generic |
|---|---|---|---|---|
| lived_experience | 21696.5 | 695.0 | 949.3 | 0 |
| prospective | 811.7 | 4788.5 | 2721.0 | 0 |
| staff_shoutout | 0 | 65.2 | 4650.5 | 168.8 |
| generic | 65.2 | 0 | 0 | 1860.2 |

| topic | pos F1 | pos P | pos R | n pos | neg F1 | neg P | neg R | n neg | macro F1 |
|---|---|---|---|---|---|---|---|---|---|
| maintenance_repairs | 0.90 | 0.97 | 0.84 | 52 | 0.82 | 0.76 | 0.88 | 69 | 0.86 |
| unit_facilities | 0.81 | 0.69 | 1.00 | 7 | 0.87 | 0.89 | 0.84 | 71 | 0.84 |
| elevators_access | 0.30 | 0.27 | 0.33 | 3 | 0.78 | 0.66 | 0.96 | 44 | 0.54 |
| pests_mold | 1.00 | 1.00 | 1.00 | 2 | 0.85 | 0.81 | 0.90 | 58 | 0.93 |
| noise | 0.95 | 0.95 | 0.95 | 15 | 0.89 | 0.89 | 0.89 | 49 | 0.92 |
| cleanliness | 0.93 | 0.88 | 0.98 | 10 | 0.88 | 0.82 | 0.93 | 56 | 0.90 |
| safety_security | 0.81 | 0.96 | 0.70 | 14 | 0.85 | 0.81 | 0.90 | 59 | 0.83 |
| parking | 0.71 | 0.55 | 1.00 | 4 | 0.70 | 0.79 | 0.63 | 41 | 0.71 |
| staff_management | 0.98 | 0.99 | 0.97 | 179 | 0.84 | 0.76 | 0.95 | 110 | 0.91 |
| leasing_process | 0.83 | 0.96 | 0.73 | 53 | 0.79 | 0.79 | 0.79 | 55 | 0.81 |
| fees_deposit | 0.71 | 0.67 | 0.76 | 11 | 0.83 | 0.71 | 1.00 | 81 | 0.77 |
| amenities | 0.94 | 0.92 | 0.95 | 52 | 0.81 | 0.80 | 0.81 | 41 | 0.87 |
| unit_building | 0.93 | 0.88 | 0.99 | 49 | 0.67 | 0.56 | 0.86 | 43 | 0.80 |
| location | 0.88 | 0.83 | 0.94 | 64 | 0.19 | 0.14 | 0.29 | 5 | 0.53 |
