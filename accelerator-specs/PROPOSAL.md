# Proposal: accelerator spec fields for the next contract version

**Status: proposal for research #40.** Nothing here changes `contracts/v1`. The v1 `spec_accelerator` object has `additionalProperties: false`, so none of these fields can go into a v1 `CatalogItem`. They live in separate evidence records here until #40 accepts, narrows or rejects them.

## What v1 has and what is missing

v1 `spec_accelerator` has `accelerator_type`, `vendor`, `model_name`, `vram_gb`, `backends`, `precisions`, `rated_power_w` and `interconnect`. It cannot say:

- how fast memory is (memory bandwidth limits decode tokens per second more than anything else on the card);
- how much compute there is, at which precision, and whether a figure assumes structured sparsity;
- which PCIe generation and link width the card uses (a PCIe 5.0 x8 card in a PCIe 4.0 slot runs at Gen 4 x8);
- the physical form factor (slots, height, length, cooling), which decides whether it fits a case or server;
- whether memory is dedicated to the device or one pool shared with the CPU (Apple silicon, AMD Ryzen AI Max, NVIDIA GB10).

## Existing designs reused

| Need | Reused from | Field here |
|---|---|---|
| Memory kind | research `research/T0-configuration/deployment-mode.md`, field dictionary: `memory_kind` = `dedicated` \| `unified` \| `system` | `memory_kind` (same name and values) |
| Bandwidth with units and basis | same dictionary and `research/T0-configuration/component-schema-compatibility.md`: `{value_gb_per_s, basis: vendor_peak \| measured}`, decimal GB/s | `memory_bandwidth_gb_s` with `rate_basis` |
| Unified memory is one pool | `component-schema-compatibility.md`, "Physical charge and host-offload semantics": unified memory is one physical pool, never CPU plus GPU capacity | `memory_installed_gb` is the single pool; `memory_addressable_gb` is a limit inside it, never added to it |
| Advertised vs allocatable vs free | research `research/T2-infrastructure/contract-proposals.md`, T2-C03 | `memory_installed_gb` is advertised only; allocatable and free bytes stay out of catalog facts |
| Bandwidth with peak qualifier, variant identity | T2-C03 and `research/T2-infrastructure/gpu-compute.md` (the L40S, H100 SXM and MI300X bandwidth note) | `rate_basis`, `variant_values` |
| Architecture and compute capability as fields | website PR #365 `docs/design/voice-builder/CONTRACT_PROPOSAL_DRAFT.md`, P4 | `architecture`, `compute_capability` |
| Fact objects with value, unit, source, locator and basis | hardware PR #2 `catalog/proposed/README.md` ("Facts") | same object shape, with `source_id` pointing into a pinned manifest |

Naming choice: the website draft calls dedicated vs unified `memory_type`. This proposal uses the research name `memory_kind` and keeps "memory type" for the memory technology (`memory_technology`: GDDR7, HBM2e, LPDDR5X). That avoids one word meaning two things.

## Field dictionary

Every fact is an object: `value`, `unit` (when the field has one), `basis` (`published`, `inferred` or `unknown`), `source_id`, `locator`, `note`, plus the qualifiers listed. `basis: unknown` means value `null` with a note saying what was checked; it is never `0` and never a guess.

| Field | Type, unit | Qualifiers | Meaning and rules |
|---|---|---|---|
| `architecture` | string | | Vendor architecture name, e.g. `Blackwell`. |
| `compute_capability` | string `N.N` | | CUDA compute capability from NVIDIA's table. Other vendors use `unknown` until #40 decides an equivalent (e.g. gfx target). |
| `memory_kind` | enum `dedicated`, `unified`, `system` | | Reused from research T0. `dedicated`: device-local memory (GDDR, HBM). `unified`: one pool shared by CPU and accelerator. `system`: the accelerator uses host RAM it does not own. |
| `memory_installed_gb` | decimal GB (10⁹ bytes) | | Advertised installed memory. For `dedicated` it equals v1 `vram_gb`. For `unified` it is the whole shared pool, counted once. |
| `memory_addressable_gb` | decimal GB | `addressable_basis`: `default`, `configured`, `measured` | Unified/system memory only: how much the accelerator may address. A kernel or firmware setting is `configured`, not a product spec. Must not exceed `memory_installed_gb`. Not allowed on `dedicated`. |
| `memory_technology` | string | | GDDR7, GDDR6X, HBM2e, LPDDR5X... |
| `memory_bus_width_bits` | integer, bit | | Memory interface width. |
| `memory_data_rate_gbps` | decimal, Gbps per pin | | Only when the vendor states it. Not back-computed from bandwidth. |
| `memory_bandwidth_gb_s` | decimal GB/s | `rate_basis`: `vendor_peak`, `measured` | Peak device-memory bandwidth. When bus width, data rate and bandwidth are all published, bandwidth must equal width / 8 × rate (checked). |
| `pcie_generation` | integer | | Host link generation. |
| `pcie_link_lanes` | integer 1, 2, 4, 8, 16 | | Electrical link width. A full-length x16 connector with an x8 link is 8, with the connector noted. |
| `physical_form` | enum `pcie_card`, `sxm_module`, `oam_module`, `mxm_module`, `integrated`, `other` | | Physical package. |
| `slot_width` | number, slot | `variant_scope` | Expansion-slot width as marketed. |
| `height_class` | enum `full_height`, `half_height`, `low_profile`, `extended_height` | `variant_scope` | Bracket/board height class when the vendor states it. |
| `card_length`, `card_height` | number, `mm` or `in` | `variant_scope` | In the unit the vendor published; no conversion is stored. |
| `thermal_solution` | string | `variant_scope` | Vendor wording: active, passive, double-flow-through. Passive needs qualified chassis airflow. |
| `rated_power` | number, W | `power_scope`: `chip`, `package`, `board`, `module`, `wall` | Replaces the scope-less v1 `rated_power_w`. NVIDIA TGP and "total board power" are `board`; an SoC package power is `package`. |

`variant_scope` says which physical variant a value describes: `product`, `nvidia_built_card` (Founders Edition dimensions) or `partner_cards_vary`. `variant_values` lists per-variant values on an `unknown` fact when the catalog record does not say which variant it is (A100 80GB: PCIe vs SXM).

### Throughput

`throughput` is a list, one entry per published rate:

| Key | Values |
|---|---|
| `precision` | `fp64`, `fp32`, `tf32`, `bf16`, `fp16`, `fp8`, `fp6`, `fp4`, `int8`, `int4`, `unspecified` |
| `pipeline` | `tensor`, `non_tensor`, `unspecified` |
| `accumulate` | `fp16`, `fp32`, `int32`, `unspecified`; `null` for non-tensor rates |
| `sparsity` | `dense`, `sparse` (vendor's structured-sparsity figure), `unspecified` |
| `value`, `unit` | number, `TFLOPS` or `TOPS` (integer precisions always TOPS) |
| `rate_basis` | `vendor_peak` or `measured` |
| `clock_basis` | `boost` when the source says peak rates use boost clock, else `unspecified` |
| `label` | the vendor's own name when precision or sparsity is not stated, e.g. `AI TOPS` |

Rules: a marketing figure whose precision or sparsity the source does not state stays `unspecified` with its label kept, even when a sibling product's datasheet defines the same label. Dense and sparse rates are separate entries; a sparse rate below its dense pair is rejected. Accumulate precision is kept because NVIDIA GeForce FP16/FP8 tensor rates halve with FP32 accumulate.

## Related enum additions (separate decisions)

These come up with the same records but change v1 enums, so #40 should decide them separately:

- `precisions`: add `fp4` (and possibly `fp6`). Blackwell datasheets rate FP4; v1 cannot list it.
- `backends`: add `vulkan`. Research PR #533 (Strix Halo observations) runs llama.cpp on Vulkan, which v1 can only call `other`.
- `vram_gb`: make it optional when `memory_kind` is `unified`, instead of forcing `0` or the whole pool. Under this proposal `memory_installed_gb` carries the pool.

## Migration impact

- **v1 records stay valid and unchanged.** Every field is additive. The 16 v1 accelerator records keep their bytes; the records here pin each one by commit and git blob id.
- **No reinterpretation.** `vram_gb` keeps meaning advertised device memory. The validator requires `memory_installed_gb == vram_gb` for dedicated devices and `rated_power == rated_power_w` where v1 has a power value.
- **Readers must accept unknown.** A consumer that sees `basis: unknown` must treat the fact as missing, not zero. A fit or speed rule that needs a missing fact returns `unknown`, never pass or fail.
- **Power scope.** v1 `rated_power_w` maps to `rated_power` with `power_scope: board` for all 16 NVIDIA cards (TGP, total board power or maximum power consumption of the card). Other vendors need the scope recorded per item.
- **A100 80GB.** The v1 record does not identify PCIe vs SXM. Bandwidth, power and form factor stay `unknown` with both variant values until the record is split.
- **Unified memory devices.** Records like an AMD Ryzen AI Max+ 395 system would use `memory_kind: unified`, `memory_installed_gb` for the pool and `memory_addressable_gb` with `addressable_basis: configured` for a tuned GPU limit. `tests/fixtures/synthetic-unified-soc.json` exercises this shape; it is synthetic and not a catalog record.

## Decisions for #40

1. Accept the field names and units above, or rename them (notably `memory_kind` over the website's `memory_type`).
2. Decide whether throughput is a list in the catalog item or a separate measurement-style record.
3. Decide `fp4`/`fp6` in `precisions`, `vulkan` in `backends`, and optional `vram_gb` for unified memory.
4. Split `nvidia-a100-80gb` into PCIe and SXM records, or keep variant-unknown values.
5. Decide whether `compute_capability` generalises to other vendors (AMD gfx target, Apple GPU family) or stays NVIDIA-only.
6. Decide where dated physical facts that vary by board partner (GeForce dimensions) belong: the GPU record, or per-board `gpu` records as in hardware PR #2.
