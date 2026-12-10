# Effi-SQL: with vs. without Lasso

- With Lasso: `/home/shreyas/xdata/lasso/experiments/effi-sql/results/bird_full_ablation_with`
- Without Lasso: `/home/shreyas/xdata/lasso/experiments/effi-sql/results/bird_full_ablation_without`
- Common queries: 62

## Headline Metrics

| Metric | Without Lasso | With Lasso | Delta |
| :--- | ---: | ---: | ---: |
| Semantic Equivalence (Verified) | 60/62 (96.8%) | 60/62 (96.8%) | +0.00 pp |
| Error Rate (Non-Equivalent) | 2/62 (3.2%) | 2/62 (3.2%) | +0.00 pp |
| Successfully Timed | 60 | 60 | +0 |
| Median speedup vs base | 1.725x | 1.633x | - |
| Geomean speedup vs base | 1.843x | 1.718x | - |
| Median speedup vs gold | 1.012x | 1.006x | - |
| Geomean speedup vs gold | 1.161x | 1.098x | - |
| Mean attempts/query | 1.0 | 1.452 | +28 total |
| Mean tokens/query | 5152 | 11876 | +416,882 total |
| Mean LLM calls/query | 0.774 | 0.452 | -20 total |

## Paired verification

| Outcome | Count |
| :--- | ---: |
| Both verified | 58 |
| Only with Lasso | 2 |
| Only without Lasso | 2 |
| Neither | 0 |

Recovered by Lasso: 236, 252

Regressed with Lasso: 257, 278

## Paired speed (queries timed in both runs)

- n = 58, median ratio (without/with) = 0.996x, geomean = 0.926x
- With-Lasso wins / losses / ties: 21 / 35 / 2

## Extra cost of the Lasso run

- Extra attempts: +28
- Extra LLM calls: -20
- Extra tokens: +416,882 (prompt +155,471, candidates +4,994, thoughts +256,417)
- Extra LLM latency: +1869.0s
- Extra tokens per extra verified query: 208441.0
- Extra attempts per extra verified query: 14.00

## Per-query details

See `comparison.csv` for every query and both runs.
