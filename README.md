<!-- showcase:banner:start -->
<p align="center">
  <img src="docs/images/banner.png" alt="pick-your-ai-hardware by Pick Your AI" width="100%">
</p>
<!-- showcase:banner:end -->

<!-- showcase:nav:start -->
**Pick Your AI** · [All repositories](https://github.com/Pick-Your-AI) · [Contributing](https://github.com/Pick-Your-AI/.github/blob/main/CONTRIBUTING.md) · [Security](https://github.com/Pick-Your-AI/.github/blob/main/SECURITY.md)
<!-- showcase:nav:end -->

<div align="center">

# Pick Your AI: Hardware

<!-- showcase:badges:start -->
![Language Python](https://img.shields.io/badge/language-Python-115E59)
![Type Dataset](https://img.shields.io/badge/type-Dataset-0F766E)
![License MIT](https://img.shields.io/badge/license-MIT-115E59)
[![CI](https://github.com/Pick-Your-AI/pick-your-ai-hardware/actions/workflows/pricing.yml/badge.svg)](https://github.com/Pick-Your-AI/pick-your-ai-hardware/actions/workflows/pricing.yml)
<!-- showcase:badges:end -->

<!-- showcase:tagline:start -->
<!-- showcase:tagline:generated sha256=1bc61fc42f45e063d5835a5f5ad6b0597654275da81f43a20fb1e55b8f317446 -->
**Source-cited hardware catalog proposals, compatibility checks, and accelerator specs for Pick Your AI.**
<!-- showcase:tagline:end -->

</div>

---

## About

The hardware catalog repository behind Pick Your AI: source-cited records and validation tooling for GPUs and other AI accelerators, PC build components (CPUs, motherboards, RAM, power supplies, cases, coolers, storage), complete systems, dated retail offers, cloud instance-hour rates, and typed PC compatibility checks.

**Lead maintainer:** `@Miliwal`
**Team:** `@lmvdz`, `@zwright8`, `@Mattycodes69`, `@appletechie`, and the Hardware & Infrastructure team

> [!NOTE]
> **Status: proposal.** Component kinds, schemas, accelerator spec backfills, vendor records, compatibility fields, and price observations in this repository are **proposed** records — not frozen `contracts/v1` catalog items. Shared data contract definitions stay in [pick-your-ai-research](https://github.com/Pick-Your-AI/pick-your-ai-research) (`contracts/v1`; changes via research `#40`). Unknown values stay explicitly `unknown` and are never coerced to compatible or zero.

## Findings

Active catalog research and validation across five tracks:

- **Proposed PC parts, systems, and reference builds (`catalog/proposed/`):** 240 JSON records across 11 proposed kinds (`cpu`, `motherboard`, `system`, `gpu`, `psu`, `memory_module`, `chassis`, `cooler`, `storage`, `offer`, `build`), including 14 reference builds.
- **Cross-vendor accelerator records (`catalog/accelerator-vendors/`):** 17 source-backed accelerator records across AMD, Intel, Apple, NVIDIA SoC/edge, Hailo, ASUS, and Google Coral (8 dedicated, 7 unified, 2 on-chip-only; 2 eligible for `contracts/v1` projection, 15 with explicit `v1_projection.blockers`).
- **Accelerator specification backfill (`accelerator-specs/`):** JSON Schema 2020-12 and 16 evidence-pinned spec records backfilling memory bandwidth, precision/sparsity throughput, PCIe, form factor, and memory architecture for all 16 NVIDIA accelerators in `pick-your-ai-research`.
- **Typed PC compatibility checker (`pc-compatibility/`):** canonical vocabulary (`vocab.json`), proposed `compat` block schema (`compat-fields.vnext.schema.json`), `normalize()` / `check()` implementation (`pc_compat.py`), accelerator crosswalk, and 20 illustrative reference builds.
- **Dated price observations (`pricing/`):** retail offers, launch MSRPs, confirmed-unavailable records, and cloud instance-hour rates covering 18 versioned targets (`pricing/coverage.json`) with a deterministic v1 Pricebook exporter (`scripts/pricing.py`).

## Method

Every factual value is stored as an evidence-backed fact object carrying its primary manufacturer or seller `source_uri`, `locator`, and check/observation date; third-party spec aggregators are avoided and large raw artifacts (manual PDFs, page captures) stay out of git (planned for external object storage such as Cloudflare R2). Missing specs or prices are recorded explicitly as `unknown` or `unavailable` so missing data never enters compatibility checks or cost arithmetic as zero.

## Data and Sources

| Path | Contents | Documentation |
| --- | --- | --- |
| `catalog/proposed/` | 240 proposed records (`cpu` 72, `motherboard` 93, `system` 36, `build` 14, `offer` 10, `gpu` 5, `psu` 3, `chassis` 2, `cooler` 2, `memory_module` 2, `storage` 1) | [catalog/proposed/README.md](catalog/proposed/README.md) |
| `catalog/accelerator-vendors/` | 17 cross-vendor accelerator records (`records/`), `crosswalk.json`, and v1 projections | [catalog/accelerator-vendors/README.md](catalog/accelerator-vendors/README.md) |
| `accelerator-specs/` | 16 backfilled NVIDIA accelerator records, JSON Schema (`schema/`), SHA-256 evidence manifest (`sources.json`), `coverage.json`, validator, and tests | [accelerator-specs/README.md](accelerator-specs/README.md) · [PROPOSAL.md](accelerator-specs/PROPOSAL.md) |
| `pc-compatibility/` | Canonical socket/DRAM/form-factor vocabulary (`vocab.json`), vNext schema, normalizer/checker (`pc_compat.py`), crosswalk, fixtures, and tests | [pc-compatibility/README.md](pc-compatibility/README.md) |
| `pricing/` | Dated retail offers, MSRPs, confirmed-unavailable checks, and AWS instance-hour rates (`observations/*.json`, `coverage.json`) | [pricing/README.md](pricing/README.md) |
| `scripts/` & `tests/` | Stdlib validators (`validate_proposed.py`, `check_builds.py`, `validate_accelerator_vendors.py`, `pricing.py`) and 70+ unit tests | [INDEX.md](INDEX.md) |
| Vocabulary & governance | Local index, draft glossary, roadmap, AI entry point, and contributor rules | [INDEX.md](INDEX.md) · [GLOSSARY.md](GLOSSARY.md) · [ROADMAP.md](ROADMAP.md) · [llms.txt](llms.txt) · [AGENTS.md](AGENTS.md) |

## Reproduce

All validators and unit tests use Python 3.12 standard library only (no third-party packages required) and run across four CI workflows (`validate.yml`, `accelerator-specs.yml`, `accelerator-vendors.yml`, `pricing.yml`):

```bash
# 1. Proposed PC parts, systems, and 14 reference builds (validate.yml)
python3 scripts/validate_proposed.py
python3 scripts/check_builds.py

# 2. Accelerator specification backfill and unit tests (accelerator-specs.yml)
python3 accelerator-specs/tools/validate.py --summary
python3 -m unittest discover -s accelerator-specs/tests -v

# 3. Cross-vendor accelerator records and crosswalk (accelerator-vendors.yml)
python3 scripts/validate_accelerator_vendors.py

# 4. Dated pricing observations, coverage, and v1 export (pricing.yml)
python3 scripts/pricing.py validate
python3 scripts/pricing.py coverage
python3 scripts/pricing.py export --out /tmp/pricebook.json

# 5. Root and typed PC compatibility unit test suites
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s pc-compatibility -p 'test_*.py' -v
```

## Limits

- Records in `catalog/proposed/`, `catalog/accelerator-vendors/`, `accelerator-specs/`, `pc-compatibility/`, and `pricing/` are draft proposals until accepted into `contracts/v1` (or vNext) via `pick-your-ai-research#40`.
- Retail and cloud prices are point-in-time dated observations, not live quotes or buyable inventory guarantees; out-of-stock listings do not establish total cost with tax and shipping.
- Multi-GPU per-GPU-hour rates exported from `pricing/` are derived from full-instance rates (`instance_hour / gpus_per_instance`) and labelled `DERIVED`.

## Notes

### Related Pick Your AI Repositories

- Shared data contract (`contracts/v1`) and T2 infrastructure research: [pick-your-ai-research](https://github.com/Pick-Your-AI/pick-your-ai-research)
- Database schema and migration design: [pick-your-ai-schema](https://github.com/Pick-Your-AI/pick-your-ai-schema)
- Verification rules and glossary/injection checks: [pick-your-ai-data-quality](https://github.com/Pick-Your-AI/pick-your-ai-data-quality)
- Catalog snapshot pipeline: [pick-your-ai-catalog-pipeline](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline)
- Shared dictionary and branded roadmaps: [pick-your-ai-knowledge-base](https://github.com/Pick-Your-AI/pick-your-ai-knowledge-base)

## License

MIT License. See [LICENSE](LICENSE).
