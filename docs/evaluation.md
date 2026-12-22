# DocuFoundry Evaluation Methodology

Run the reproducible benchmark at any time:

```powershell
uv run python scripts/seed_samples.py
uv run python scripts/seed_mixed_corpus.py
uv run python scripts/run_benchmark.py
```

Measured outputs are written to:
- `evaluation/reports/benchmark_results.json`
- `evaluation/reports/benchmark_report.md`

## Metrics Tracked

- **Classification**: accuracy, macro F1, per-class F1, confusion matrix.
- **Extraction**: overall & per-field normalized accuracy, line-item count accuracy.
- **Evidence**: percentage of ground-truth fields backed by verified region evidence.
- **Workflow safety**: automation rate, review rate, and **auto-approval precision** (`correct_auto_approvals / total_auto_approvals`).
- **Operations**: p50 / p95 end-to-end latency and estimated cost per document.

All reported numbers come directly from executing the benchmark script against the local corpus.
