# ADR 003: Multi-Signal Operational Risk Score (Not Uncalibrated Probability)

## Context
A raw model confidence score ignores OCR quality, schema validity, arithmetic checks, and evidence grounding.

## Decision
Combine six transparent signals into a weighted operational score:
- Model confidence (0.25)
- Classifier confidence (0.15)
- OCR/text quality (0.15)
- Schema validity (0.15)
- Business rule pass rate (0.20)
- Evidence coverage ratio (0.10)

Cap the final score at `0.59` whenever a critical check (`tax_math`, `schema_validation`, or `evidence_mismatch`) fails, ensuring automatic review routing.

## Consequences
- Deterministic validation overrides overly confident extraction errors.
- Documentation explicitly warns that the score is not a statistically calibrated probability.
