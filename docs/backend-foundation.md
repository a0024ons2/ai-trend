# AI Trend — Phase 1-1 backend foundation

This is a source-only migration from the already-tested manual probes. Existing
workflows remain unchanged. No automatic schedule, billing setup, or Pages
deployment is added. No real news, account data, or API keys are committed.
The source inventory is an auditable export of the fixed collector policies;
edit the policies deliberately and regenerate the inventory when changing sources.

## Structure

- `pipeline/collectors/`: independent publisher-specific acquisition/parsing modules
- `pipeline/collect.py`: isolated review-only collection
- `pipeline/enrich.py`: bounded Gemini enrichment; no retries on failure
- `pipeline/snapshot.py`: snapshot v1 validation and update/retain logic
- `config/limits.json`: reviewed limits (fail closed on unreviewed changes)
- `config/source-inventory.json`: manifest of 55 source checks, not a whitelist override
- `schemas/snapshot-v1.schema.json`: JSON Schema Draft 2020-12
- `tests/`: synthetic fixtures and offline regression tests

## Local tests

Python 3.11+ (standard library only). From the repository root:

    python -m unittest discover -s tests -t . -v

An explicitly requested manual review collection, using public sources only:

    python -m pipeline.collect .review/run-001

Create `.review` first, then use a nonexistent run directory. The collector never
passes the Gemini key to subprocesses. Enrichment is separate and needs the
dedicated free-tier key in the GEMINI_API_KEY environment variable; don't
enable billing, use a paid key, or commit a key. Do not run enrichment until
the account's free-tier limits have been confirmed.

    python -m pipeline.enrich .review/run-001

Both commands produce review-only bundles (not publishable snapshots).
The snapshot validator is wired to synthetic tests, not yet to live review
bundles. A reviewed initial baseline, evidence mapping, Japanese title handling,
change detection, robust previous-snapshot recovery, stable identifiers and
the publication gate are remaining Phase 1 work. Do not publish empty,
synthetic or unreviewed results. No automatic data commits.

## Deferred scope

LibreChat and similar AI integration platforms, local runtimes and agent
frameworks are future refinements in the LLM/OSS category. Five news categories
and three main app screens remain unchanged.
