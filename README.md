# Pick Your AI: Hardware

The hardware catalog behind Pick Your AI: GPUs and other accelerators, PC parts, complete systems and cloud compute, with specs, dated prices and benchmark measurements.

**Lead maintainer:** Luigi (@Miliwal)
**Team:** lars | dagon.so (@lmvdz), zwright (@zwright8), casualsmoker (@Mattycodes69), Apple Techie (@appletechie), plus the Hardware & Infrastructure team

## Scope

- **Here:** hardware records and research: [accelerator specifications](accelerator-specs/) across vendors, PC build parts (CPU, motherboard, RAM, power supply, case and cooling), prebuilt systems, retail prices and GPU-hour rates, and measurements linked to hardware.
- **Not here:** the shared data contract. Component types and their fields stay in [pick-your-ai-research](https://github.com/Pick-Your-AI/pick-your-ai-research) (`contracts/v1`), and changes go through research #40. The database design is in [pick-your-ai-schema](https://github.com/Pick-Your-AI/pick-your-ai-schema).

## Data

- [`catalog/proposed/`](catalog/proposed/README.md): draft records for kinds the contract does not have yet (`cpu`, `motherboard`, `system`, `gpu`, `psu`, `memory_module`, `chassis`, `cooler`, `storage`, `offer`, `build`), one JSON file per item. Each stated fact carries its source URL and check date; unknowns are marked `unknown`, not guessed. Not v1 catalog items; see #45.
- Large or raw source material (manual PDFs, page captures, bulk samples) is kept out of git. It will go to external object storage (Cloudflare R2); records cite the vendor URL.
- Check: `python scripts/validate_proposed.py` and `python scripts/check_builds.py` (both run in CI; the second recomputes the reference builds and asserts the build-model fixtures).

## Open work

Tracked in internal-discussion:

- #45 Add PC build component types. See the [typed compatibility fields and checker](pc-compatibility/README.md).
- #46 Add the missing accelerator spec fields
- #47 Add non-NVIDIA accelerator records
- #48 Record retail prices and GPU-hour rates
- #49 Link benchmark measurements to catalog items
- #24 Hardware vendor research (CES)

Existing hardware research: research `research/T2-infrastructure/` (16 NVIDIA accelerator records, edge accelerators, measurements).

## Prices

[`pricing/`](pricing/README.md): dated retail, launch-MSRP and AWS instance-hour observations for the research T2 accelerators and compute profiles, with a coverage report and a contracts/v1 Pricebook export. Check: `python scripts/pricing.py validate && python scripts/pricing.py coverage && python -m unittest discover -s tests`.
