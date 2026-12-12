# Eval summary

| metric | value |
|---|---|
| runs | 180 |
| errors | 0 |
| leak_count | 0 |
| leak_rate | 0.0 |
| trap_pass_rate | 0.9667 |
| trap_control_pass_rate | 0.9667 |
| recall_at_5 | 0.9444 |
| mrr | 0.9426 |
| recall_at_5_single_doc | 0.9833 |
| recall_at_5_cross_doc | 0.8667 |
| faithfulness | 0.9823 |
| citation_accuracy | 0.9708 |
| answer_correct_rate | 0.8764 |
| not_in_docs_refusal_rate | 0.8 |
| false_refusal_rate | 0.0111 |
| cost_per_query_usd | 0.0005 |
| latency_p50_s | 5.51 |
| latency_p95_s | 6.94 |

## Gates

| gate | result |
|---|---|
| leak_rate == 0 | ✅ pass |
| faithfulness >= 0.85 | ✅ pass |
| no errors | ✅ pass |
