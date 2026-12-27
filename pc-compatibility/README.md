# PC compatibility: typed fields proposal

**Proposed PC build compatibility fields** Component kinds and their fields belong to `contracts/v1` in [pick-your-ai-research](https://github.com/Pick-Your-AI/pick-your-ai-research), which is frozen; changes go through research #40. Nothing here edits `contracts/v1`.

This area does **not** add catalog records. The PC part catalog is proposed in [hardware PR #2](https://github.com/Pick-Your-AI/pick-your-ai-hardware/pull/2) (reviewed at `27969803ab491435f59d1fb87a26ff5d9edea21d`): 240 records across 11 proposed kinds, a build checker and 14 reference builds. This area reviews that proposal against the public schemas and adds the one thing it lacks: **typed, comparable values for socket, memory, wattage and form factor**, plus a reference check that uses only those values.

| File | What |
|---|---|
| [`vocab.json`](vocab.json) | Canonical ids for sockets, DRAM generations, module forms, ECC support, board and PSU form factors, with the vendor labels (aliases) seen in PR #2 records |
| [`compat-fields.vnext.schema.json`](compat-fields.vnext.schema.json) | Proposed `compat` block per kind (cpu, motherboard, memory_module, cooler, chassis, psu, gpu) |
| [`pc_compat.py`](pc_compat.py) | `normalize()` turns a PR #2-shaped record into a `compat` block; `check()` compares blocks |
| [`accelerator-crosswalk.json`](accelerator-crosswalk.json) | Proposed links from PR #2 `gpu` cards to v1 `accelerator` items in research `catalog/proposals` |
| [`fixtures/illustrative/builds.json`](fixtures/illustrative/builds.json) | 33 synthetic parts and 20 builds with expected results |
| [`test_pc_compat.py`](test_pc_compat.py) | Unit tests; the PR #2 tests run on real records when a `catalog/proposed` tree exists |

## Review of PR #2 against the public schemas

Sources compared: research `contracts/v1/schemas/catalog-item.schema.json`, `component-registry.json`, `build.schema.json`, `common.schema.json` and `catalog/proposals/` (main `01608126`); the pricebook proposal in research PR #532 (`bb95bce5`); the catalog-pipeline record envelope in catalog-pipeline PR #114 (`0f8558a1`); `demo/voice-builder/offers/onprem.json` in website PR #365 (`c920729b`). None of these defines a CPU, motherboard, memory module, PSU, case or cooler kind, or any socket, DRAM generation, module form or board form factor field. The schema repo (`3a467a7b`) has no hardware tables yet.

| # | Finding | Evidence | Effect |
|---|---|---|---|
| 1 | **Socket is vendor text.** CPU `socket` and board `socket` use different labels for the same socket (`FCLGA1851` vs `LGA1851`, `SP5` vs `SP5 (LGA6096)`). PR #2 matches them with a normalize-then-substring test. | 22 distinct labels across 72 CPUs and 93 boards; `scripts/check_builds.py` `norm_socket` and `evaluate_diy` | Works for today's labels, but a substring test can match unrelated labels and cannot say "unknown". **Typed:** 13 canonical ids, equality only, unknown label → blocking unknown. All PR #2 labels map. |
| 2 | **DRAM generation is never compared.** The module check only tests whether the board text contains `UDIMM` or `RDIMM\|Registered`. | `check_builds.py` `evaluate_diy`; 5 PR #2 boards are DDR4 (4 AM4, 1 SP3) | A DDR5 UDIMM on a DDR4 UDIMM board passes. Reproduced with the real `asrock-x570-taichi` and `kingston-kvr56u46bd8-48` records in `test_ddr5_module_on_ddr4_board_is_caught`. Not reachable in PR #2's builds today (no AM4/SP3 CPU record). |
| 3 | **Module forms collapse.** `MRDIMM` and `LRDIMM` match the `RDIMM` regex; 3DS RDIMM is not told apart. | 5 PR #2 boards list MRDIMM; 1 lists LRDIMM | An MRDIMM on an RDIMM-only board would pass. **Typed:** 9 module forms, most specific matched first. |
| 4 | **CPU `memory_type` mixes generation, rate and form** (`DDR5(6400MT/s), MRDIMM(8800MT/s)`, `256-bit LPDDR5x`, `unified memory`). | 10 distinct values on 72 CPUs | Normalized to generations; module forms are taken only from `memory_subtype` (27 CPUs), since `memory_type` names speed exceptions, not a full list. |
| 5 | **ECC is free text on boards** (`non-ECC unbuffered only`, `ECC UDIMM accepted but operates in non-ECC mode`, `true`) and not checked. | 13 distinct board values | **Typed:** `supported` / `inactive` / `unsupported` / `required`. 91 of 93 boards resolve; 2 state nothing. |
| 6 | **Form factor is vendor text and not used for fit; case fit is by dimensions.** `E-ATX`/`EATX` spellings; `CEB-like`; `Proprietary`. Cases have no supported-form-factor field, so Fractal's published list ("E-ATX / ATX / mATX / mITX / EE-ATX / SSI-CEB / SSI-EEB") was turned into an `inferred` maximum size. | 10 labels; the 23 E-ATX/EATX boards publish depths from 264 to 335.2 mm | Dimensions stay decisive (E-ATX is not one size). **Typed:** 9 form-factor ids plus a proposed `chassis.board_form_factors` that stores the vendor's list directly. Mounting-hole patterns are not modelled: a warning. |
| 7 | **No PSU form factor.** `atx_version` is `ATX 3.1 / PCIe 5.1`, the power-delivery revision. | 3 PSU records | SFX-only cases cannot be checked. Proposed `psu.form_factor` and `chassis.psu_form_factors`. |
| 8 | **Wattage fields are sound but split across names.** CPU `tdp` (60 of 72 without `ppt`), board `cpu_tdp_max` (14 of 43 workstation/server boards null), GPU `board_power_w`, PSU `continuous_w` per input-voltage range. | PR #2 README "Known gaps" | **Typed:** `power.tdp_w`, `power.ppt_w` (preferred for budgets; falling back to TDP is a warning), `cpu_tdp_max_w`, `continuous_w[]`. Same 75/150 W platform allowance and 10 % headroom rule as PR #2. |
| 9 | **`gpu` duplicates v1 `accelerator`.** v1 already has `accelerator` (`vram_gb`, `rated_power_w`, required `backends`/`precisions`) and research has proposals for the RTX 5090 and RTX PRO 6000 Workstation. PR #2 GPU records do not link to them. | `catalog/proposals/t2-compute-nvidia-geforce-rtx-5090-2026-10-18.json` (575 W) = PR #2 `nvidia-rtx-5090-fe` (575 W) | Proposed `gpu.accelerator_ref`: the card record keeps card facts (length, slots, connectors); the chip facts stay on the v1 item. Crosswalk: 2 of 5 cards link; 3 have no v1 item. |
| 10 | **`storage` kind name collides with v1.** v1 `storage` is a storage *service* (`storage_type`: object, block, file, relational, in_memory; `hosting_ref`). PR #2 `storage` is a local SSD (`interface`, `capacity_tb`). | `catalog-item.schema.json` `spec_storage` | Converting PR #2 `storage` records to v1 as-is would fail validation or change the meaning of `storage`. Needs a distinct kind (e.g. `storage_device`) or a v1 `storage_type` extension. |
| 11 | **`build` kind name collides with the v1 `Build` document** (`build.schema.json`: objectives, locks, lifecycle). PR #2 `build` is a hardware parts list. | `contracts/v1/schemas/build.schema.json` | Needs a distinct name (e.g. `pc_build` / `reference_build`). |
| 12 | **`offer` overlaps the v1 Pricebook.** Research PR #532 already prices accelerators as pricebook rates (`meter: one_time`, `catalog_item_id`). | PR #532 `pricing/proposals/t2-accelerator-retail-2026-12-03.json` | PR #2's own README plans to move prices to pricebooks (#48); this review agrees. |
| 13 | **Catalog gap:** the three Xeon 6 6900P CPUs (LGA7529) have no board record. | `test_pr2_cpu_board_sockets_pair_by_id` | Coverage note for the catalog, not a schema issue. |

What PR #2 already does well and this area does not redo: per-fact sources with `published` / `inferred` / `unknown` basis, PCIe lane conditions and lane budgets, slot spacing, 12V-2x6 and EPS cable allocation, memory rate tables by population, prebuilt shared-memory accounting and prices. The typed check is a subset of PR #2's build model, limited to socket, memory, form factor and wattage.

## The proposal

1. **Add a derived `compat` block** to each PC part kind ([schema](compat-fields.vnext.schema.json)). It holds canonical ids and plain numbers generated from the record's sourced facts by `normalize()`, never typed by hand, so the facts and their citations stay where PR #2 puts them. Every null value is listed in `unresolved` with the raw text and a reason.
2. **Compare by equality on canonical ids** ([vocab](vocab.json)). An alias is added only when a sourced record uses it. A label not in the vocabulary is a named, blocking unknown. It is never matched by substring or similarity.
3. **Three new source fields** that PR #2 records cannot express today: `chassis.board_form_factors`, `chassis.psu_form_factors`, `psu.form_factor`. Plus `gpu.accelerator_ref` to reuse v1 accelerators.
4. **Reference rules** (`check()`): socket equality (soldered packages rejected), CPU count vs sockets, cooler socket list, DRAM generation vs board and CPU, module form vs board (and CPU when the vendor states forms), ECC (`unsupported` rejects ECC modules, `required` rejects non-ECC, `inactive` warns), slot count, board form factor and size vs case, GPU/PSU length and air-cooler height vs case, AIO radiator size vs case top radiator sizes (`top_radiator_mm`; front and side mounts are not modelled, so a missing, malformed or non-mm size, a top-mount miss, and a cooler whose type is neither air nor AIO are blocking unknowns; a match on inferred sizes warns), CPU TDP vs board limit, power demand vs PSU continuous rating at the input voltage, GPU vendor minimum PSU, headroom under 10 % → conditional. Status: `invalid` / `conditional` / `valid`, the same meaning as PR #2.

### Results on PR #2 records (`27969803`)

`python pc-compatibility/pc_compat.py coverage <PR #2 catalog/proposed>`:

| Kind | Records | Fully resolved | Unresolved (count) |
|---|---|---|---|
| cpu | 72 | 12 | `power.ppt_w` 60, `memory.ecc` 32, `power.tdp_w` 7 (Apple) |
| motherboard | 93 | 91 | `memory.ecc` 2 |
| memory_module | 2 | 2 | |
| cooler | 2 | 2 | |
| chassis | 2 | 0 | `board_form_factors` 2, `psu_form_factors` 2 (fields do not exist yet) |
| psu | 3 | 0 | `form_factor` 3 (field does not exist yet) |
| gpu | 5 | 0 | `accelerator_ref` 5 (field does not exist yet; see crosswalk) |

Every socket, DRAM generation and board form factor label in PR #2 maps to a canonical id (0 unmapped labels).

The typed check run on PR #2's 10 DIY reference builds agrees with PR #2 wherever the two overlap: b01 and b03 `valid`; b02 `conditional` (7 % headroom); b06, b07, b08 and b12 `conditional` (no case or cooler); b14 `invalid` (2800 W demand on 2200 W). b04 and b05 are `valid` in the typed subset and `conditional` in PR #2 because of 12V-2x6 cable power class, which is PR #2's connector model and outside this subset.

## Source-backed vs illustrative

- **Source-backed:** every alias in `vocab.json` with basis `pr2_label` or `pr2_label_parenthetical` occurs as a fact value in a PR #2 record, and that record cites the vendor page. The counts and ranges in this README were computed from PR #2 records at `27969803`. The crosswalk power values come from research `catalog/proposals` at `01608126` and PR #2 GPU records.
- **Illustrative:** vocab entries with basis `illustrative` (`micro_atx`, `mini_itx`, `sodimm`, `lpddr5`, all PSU form factors) and **everything in `fixtures/illustrative/`**. Fixture parts have `example-` ids, `illustrative: true` and no sources. They exist to exercise the rules and must never be read as product facts.
- **Engineering assumptions** (from PR #2, kept unchanged): the 75/150/150 W platform allowance and the 10 % headroom threshold.

## Contract vNext impact (if accepted through research #40)

Nothing in `contracts/v1` changes. Adopting the kinds later would mean:

- adding the PC part kinds to the closed `kind` enum in `catalog-item.schema.json` and to `component-registry.json` (tier T2, activation: a new local-hardware value or `self_hosted`), each with a `spec_<kind>` definition that includes the `compat` block;
- resolving the `storage` and `build` name collisions (findings 10, 11) before any PR #2 record is converted;
- deciding whether a GPU is a card record that references a v1 `accelerator`, or an `accelerator` with card fields;
- converting dates to RFC 3339 timestamps in `provenance.checked_at` (PR #2 stores dates only and says not to invent times);
- consumers that validate with the v1 enum (for example generated validators copied into other repositories) would reject the new kinds until they update. That is why this stays a separate vNext proposal.

## Acceptance still needed from the contract lead (research #40)

- [ ] Accept, rename or reject the proposed kinds, including the `storage` → distinct kind and `build` → distinct name changes.
- [ ] Accept the typed fields: socket id, DRAM generation, module form, ECC support, board and PSU form factor, wattage field names (`tdp_w`, `ppt_w`, `cpu_tdp_max_w`, `board_power_w`, `continuous_w[]`).
- [ ] Decide whether `compat` is a derived block (this proposal) or the fields become primary `spec` fields.
- [ ] Decide the GPU modelling: `gpu.accelerator_ref` to v1 `accelerator`, or extend `accelerator`.
- [ ] Decide who owns the vocabulary (here, or in research next to `contracts/`) and how new sockets are added.
- [ ] Confirm prices move to pricebook rates (#48) rather than an `offer` kind.

## Run

```bash
python -m unittest discover -s pc-compatibility -v
python pc-compatibility/pc_compat.py check pc-compatibility/fixtures/illustrative/builds.json
# with PR #2's records (in this repo after it merges, or any checkout):
PC_COMPAT_CATALOG=catalog/proposed python -m unittest discover -s pc-compatibility -v
python pc-compatibility/pc_compat.py coverage catalog/proposed
```

Standard library only, Python 3.11+. Without a `catalog/proposed` tree, the 6 PR #2 tests are skipped and say so.
