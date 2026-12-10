# Effi-SQL: with vs. without Lasso

- With Lasso: `/home/shreyas/xdata/lasso/experiments/effi-sql/results/pilot_5q_with`
- Without Lasso: `/home/shreyas/xdata/lasso/experiments/effi-sql/results/pilot_5q_without`
- Common queries: 5

## Headline

| Metric | Without Lasso | With Lasso | Delta |
| :--- | ---: | ---: | ---: |
| Verified | 4/5 (80.0%) | 5/5 (100.0%) | +20.00 pp |
| Timed | 4 | 5 | +1 |
| Median speedup vs base | 1.049x | 1.257x | - |
| Geomean speedup vs base | 0.657x | 1.287x | - |
| Mean attempts/query | 1.0 | 1.4 | +2 total |
| Mean tokens/query | 2732 | 8599 | +29,333 total |
| Mean LLM calls/query | 1.0 | 0.4 | -3 total |

## Paired verification

| Outcome | Count |
| :--- | ---: |
| Both verified | 4 |
| Only with Lasso | 1 |
| Only without Lasso | 0 |
| Neither | 0 |

Recovered by Lasso: 236

## Paired speed (queries timed in both runs)

- n = 4, median ratio (without/with) = 1.002x, geomean = 1.751x
- With-Lasso wins / losses / ties: 2 / 2 / 0

## Extra cost of the Lasso run

- Extra attempts: +2
- Extra LLM calls: -3
- Extra tokens: +29,333 (prompt +14,468, candidates +117, thoughts +14,748)
- Extra LLM latency: +97.9s
- Extra tokens per extra verified query: 29333.0
- Extra attempts per extra verified query: 2.00

## Per-query details

See `comparison.csv` for every query and both runs.
