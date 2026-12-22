# DocuFoundry Benchmark Report

Measured on **35 synthetic documents** (invoices, purchase orders, receipts, and edge cases).
All numbers below were produced directly by running `scripts/run_benchmark.py`.

| Backend | Class Acc | Macro F1 | Field Acc | Line-Item Acc | Auto-Approval Prec | Review Rate | p50 ms | p95 ms | Est. Cost/Doc |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `simple_text` | 1.000 | 1.000 | 0.885 | 0.000 | 1.000 | 0.714 | 314.8 | 396.0 | $0.00013 |
| `layout_rules` | 1.000 | 1.000 | 0.995 | 1.000 | 1.000 | 0.057 | 305.0 | 383.3 | $0.00020 |

## Per-Field Accuracy (`layout_rules`)

- `currency`: 1.000
- `invoice_date`: 1.000
- `invoice_number`: 1.000
- `merchant_name`: 1.000
- `order_date`: 1.000
- `po_number`: 1.000
- `receipt_date`: 1.000
- `receipt_number`: 1.000
- `subtotal`: 1.000
- `tax`: 1.000
- `total`: 0.971
- `vendor_name`: 1.000
