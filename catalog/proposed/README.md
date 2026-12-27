# Proposed PC build records: CPUs, motherboards, systems, parts and reference builds

**Status: draft.** `cpu`, `motherboard`, `system`, `gpu`, `psu`, `memory_module`, `chassis`, `cooler`, `storage`, `offer` and `build` are **proposed kinds**. They are not in the shared contract (`contracts/v1` in [pick-your-ai-research](https://github.com/Pick-Your-AI/pick-your-ai-research)), so these files are not v1 `CatalogItem`s and the research validators do not cover them. Adding the kinds is internal-discussion #45; contract changes go through research #40. Field names here are input to that proposal, not a decision. Once the kinds are accepted, the records get converted to the accepted shape.

| Directory | Records | What |
|---|---|---|
| `cpu/` | 72 | AMD (45: EPYC 9005/9004/8004/4005, Threadripper and Threadripper PRO 7000/9000, Ryzen 9000, Ryzen AI Max 300), Intel (20: Xeon 6, Xeon W, Core Ultra Series 2), Apple (7: M5 Pro/Max/Ultra and M6 SoCs) |
| `motherboard/` | 93 | 50 desktop boards (ASUS 22, MSI 13, ASRock 8, GIGABYTE 7: AM5, LGA1851, AM4, LGA1700) and 43 workstation/server boards (Supermicro 12, ASRock Rack 12, Gigabyte 9, ASUS 7, ASRock 3: SP5, sTR5, LGA4677, LGA4710, SP6, SP3) |
| `system/` | 36 | 27 priced prebuilt systems (small AI PCs on GB10, Ryzen AI Max+ 395 and Apple silicon; workstations) and 9 link-only records |
| `gpu/` | 5 | NVIDIA GeForce RTX 5090 FE and RTX 3090 FE; RTX PRO 6000 Blackwell Workstation, Max-Q and Server Edition |
| `psu/` | 3 | Corsair HX1000i and HX1500i (ATX 3.1), Seasonic PRIME PX-2200 |
| `memory_module/` | 2 | Kingston DDR5 48 GB UDIMM (5600) and 64 GB RDIMM (6400) |
| `chassis/` | 2 | Corsair iCUE LINK 3500X, Fractal Define 7 XL |
| `cooler/` | 2 | Corsair NAUTILUS 360 RS (AIO), Noctua NH-U14S TR5-SP6 (air) |
| `storage/` | 1 | Samsung 990 PRO 2 TB |
| `offer/` | 10 | single price observations for 5 CPUs, 2 boards and 3 link-only systems that carry no usable price of their own |
| `build/` | 14 | reference builds: 10 DIY parts lists (AM5, TRX50, WRX90, SP5, LGA4710) and 4 priced prebuilts (Strix Halo, DGX Spark, Mac Studio, Supermicro 4-GPU server); 6 `valid`, 7 `conditional`, 1 `invalid` |

Snapshot: everything was checked on **2026-12-03**, except facts and prices taken over from the linked `onprem.json` records (DGX Spark, Mac Studio, Supermicro server), which were checked on 2026-12-02, and 64 facts in 40 records that were read again or added on 2026-12-23 and 2026-12-26 (each fact carries its own `checked_at`). [SPOTCHECKS.md](SPOTCHECKS.md) has the same-day spot checks (0 mismatches).

## How the data was collected

By hand, one product at a time, from vendor pages and official vendor PDF manuals:

- **CPUs:** AMD product pages, Intel ARK pages (opened one at a time at low volume) and Apple tech-specs pages.
- **Motherboards:** the vendor's user or server manual (cited to the page) plus the vendor product page. Slot spacing and GPU fit were measured from the manual's layout drawing and marked `inferred`.
- **Systems:** first-party store or vendor configuration pages, with the price shown on the check date.
- **GPUs, PSUs, memory, cases, coolers, SSD:** vendor product pages, datasheets and manuals (NVIDIA, PNY, Corsair, Seasonic, Kingston, Fractal, Noctua, Samsung).
- **Prices (`offer/` and part `price` facts):** one retailer or vendor store page per item (CDW, Central Computer, ASUS eShop, Corsair store), as displayed on the check date. The three link-only system offers copy the price from the linked `onprem.json` record, with its vendor source.

No third-party spec or price database was used or copied.

## Record shape

One JSON file per record, named `<id>.json`. The envelope follows the v1 `CatalogItem` where it can:

| Field | Meaning |
|---|---|
| `schema_version` | `proposed-0.1`, so nothing mistakes these for v1 `1.0.0` items |
| `contract_status` | always `proposed` |
| `id` | v1 id pattern `^[a-z][a-z0-9._:-]{2,119}$`, unique across all kinds |
| `kind` | one of the proposed kinds above; the directory name |
| `tier` | `T2` |
| `name`, `version`, `updated_at` | display name; `version` and `updated_at` are the snapshot date |
| `spec` | the facts (below) |
| `provenance` | v1 provenance entries (`source_uri`, `checked_at`, `verification_status`, `notes`), one per distinct source the record cites |

v1 fields that are left out because they would have to be invented: `status` (product lifecycle), `billing_class` and `license`. v1 `checked_at` is an RFC 3339 timestamp; only the date was recorded, so dates stay `YYYY-MM-DD`. Do not add a time of day when converting.

### Facts

Every leaf fact in `spec` is an object:

```json
{"value": 12, "source_uri": "https://www.supermicro.com/manuals/motherboard/H13/MNL-2545.pdf", "locator": "PDF p.31, DIMM population guide, channels A1-L1", "checked_at": "2026-12-03", "basis": "published", "note": "12 DIMM slots at 1DPC = one DIMM per channel A..L."}
```

| Key | Meaning |
|---|---|
| `value` | the fact; `null` when unknown or absent |
| `unit` | unit of `value`, when it has one |
| `source_uri` | the page or PDF the fact was read from (required unless `basis` is `unknown`) |
| `locator` | where in the source: `p.N` / `PDF p.N` page, spec-table section or ARK section, as written down at entry time |
| `checked_at` | date the source was read |
| `basis` | `published`: the source states it. `inferred`: our reading or measurement of the source (for example a slot position measured on a layout drawing), never a vendor statement. `unknown`: not found or not transcribed; the value stays `null` (or partial, with the reason in `note`) |
| `note` | conditions, caveats and conflicts |

`basis` is about what the source says. `verification_status` in `provenance` is the v1 field about independent checking: every entry is `unverified`, because a same-day re-read is a source check, not independent verification.

Page numbers: on workstation/server boards, `PDF p.N` is the page index in the PDF file, not the printed page number. On desktop boards, `p.N` is the page as cited at entry time.

Counts: 5,419 facts, 3,979 `published`, 437 `inferred`, 1,003 `unknown`.

### Kind conventions

**cpu**

- `part_class` is `cpu`, or `soc` for the Apple parts with integrated GPU and unified memory. Unified-memory fields depend on #46.
- `pcie_lanes_cpu_*` are CPU-native lanes only. Chipset lanes are not counted.
- `memory_speed_by_population` is the vendor-stated maximum per DIMM population, never XMP/EXPO. AMD Ryzen pages state speed by DIMM count × rank. EPYC and Threadripper pages state a single "up to" speed. Intel ARK states a speed per memory type only (no DPC or rank table), so those rows have `dimms_per_channel: null`.
- `launch_price` is the price the vendor gave at launch, from launch-period material; it stays `unknown` without one. `vendor_price_guidance` is what the vendor's product page shows on the check date (AMD 1kU price, Intel Recommended Customer Price). Neither is a retail price.

**motherboard**

- Slot `root` is `CPU` (CPU-direct lanes) or the chipset (behind the chipset uplink; never counted as CPU lanes). Lanes are electrical lanes.
- `atx_position`: 1 is the expansion position nearest the CPU socket, 7 the bottom-most ATX position. It is our measurement on the manual's layout drawing, not a vendor statement, even inside a slot fact whose `basis` is `published` (the slot's lanes and generation are the published part).
- `memory.speed_by_population` rows are the board vendor's rates exactly as stated; `oc: true` marks overclock/XMP/EXPO rates, which are not guaranteed.
- Nested values: `pcie_slots[].value` is `{id, mechanical, electrical_lanes, gen, root, root_port, shares_with, atx_position, conditional[], notes}`, plus `cpu_socket` on workstation/server boards and `layout_offset_from_bottom_edge_mm` on desktop boards. `conditional[]` rows are `{when, lanes or width, gen, state, note}` with the keys the source supports. `memory.speed_by_population` rows are `{cpu, dpc, dimms, ranks, mt_s, oc}`, plus `module`, `board_rev`, `profile`, `slots` or `note` where the source gives them. Workstation/server boards add `platform`, `cpu_tdp_max`, `numa_notes` and `mcio_slimsas[]`, and list their main sources in `sources`.

**system**

- `price.value` is `{amount, currency, date, promo, promo_detail, compare_at}`. `promo: true` when the page shows a sale, a strikethrough compare-at price or a discount. Prices are point-in-time US list or sale prices as displayed.
- `configuration.cpu_ref` points to a `cpu/` record when the CPU is catalogued (checked by the validator).
- On SoC systems (GB10, Strix Halo, Apple) the GPU is integrated and shares the unified memory pool. Never add it to system RAM.
- Link-only records (`link_only: true`) carry no facts of their own. They point to `demo/voice-builder/offers/onprem.json` in [pick-your-ai-website PR #365](https://github.com/Pick-Your-AI/pick-your-ai-website/pull/365), which is the authoritative record for those systems (it is not merged yet). `summary` repeats that record's headline.

**gpu, psu, memory_module, chassis, cooler, storage**

- `gpu`: `thickness_slots` is the vendor-marketed width; `clearance_slots` is what the vendor says must stay free (used for spacing; they differ on the RTX 5090 FE). `power_options` lists alternative supplementary-power sets, one of which must be met: `{v12x6, min_cable_w}` or `{pcie8_cables}`. `thermal` starting with `passive` means the card needs vendor-qualified chassis airflow.
- `psu`: `continuous_w` rows are `{input_v_min, input_v_max, watts}`; there is no rating outside them (the PX-2200 is rated for 200-240 V only). `connectors` is `{atx24, eps8_cables, pcie8_cables[] (heads per cable), v12x6_cables[] ({kind, rated_w})}`.
- `memory_module`: `payload_bits` is the data width per module (64 for DDR5; ECC bits excluded from bandwidth).
- `chassis`: `max_board_mm {w, d}`, `max_gpu_length_mm`, `max_psu_length_mm`, `max_cooler_height_mm`, `top_radiator_mm[]`, `expansion_slots`.
- Part `price.value` is `{amount, currency, price_type, availability}`. `price_type` is `offer` (a store's current price), `launch_msrp` (the vendor's launch price) or `reference_1ku`. `value: null` with `basis: unknown` and a `note` when no price was collected (RTX 3090: discontinued; RTX PRO 6000 Server Edition: only sold inside a system).

**offer**

- `item_ref` is the `id` of the priced cpu, motherboard or system record (checked by the validator); `price` has the part price shape above. An offer takes precedence over the item's own `price` fact.

**build**

- Inputs: `build_kind` (`diy` or `prebuilt`), `settings` (`class`: desktop, workstation or server; `input_voltage_v`), `parts` (record ids: `board`, `cpu {ref, count, support_match}`, `memory {module, modules, rate_rows[]}`, `gpus[] {ref, slot}`, `m2[] {slot, ref}`, `psu {ref, count}`, `case`, `cooler`; a prebuilt has `system` and `soc`), `requirements` (site requirements such as a 200-240 V circuit), `notes`. `rate_rows[]` `{ref, path, row}` picks the CPU and board rate-table rows that apply to the population.
- `condition_bindings` maps the board's free-text lane conditions (for example `M.2_2 enabled`) to predicates over the installed parts: `{slot}`, `{m2}`, `{cpu_model_re}`, `{setting, equals}`, combined with `all`, `any`, `not`. A condition with no binding becomes a blocking unknown.
- Prebuilts carry `system_facts` (unified memory size, bus width and rate or stated bandwidth, GPU allocation cap, GPUs/CPUs with record ids, PSU) as facts.
- Generated by `scripts/check_builds.py --write`, never edited by hand: `derived` (`memory`, `pcie`, `accelerator_memory`, `mechanical`, `power`, each with a `derivation` string), `validity` and `price`, and the build's `provenance`. CI fails if they drift from a recomputation.
- `validity.status`: `invalid` when a sourced fact rules the build out (`reasons`); `conditional` when nothing rules it out but a blocking unknown remains; `valid` when every checked constraint passes. `unknowns[]` are `{name, blocks}`; non-blocking unknowns, `warnings` and `requirements` are listed on valid builds too.
- `price.status`: `complete` (every line is a current offer), `complete_reference` (every line priced, at least one at launch MSRP or a reference price), `partial` (at least one line unpriced: `total` is `null`, `known_subtotal` sums the rest and `missing[]` names each unpriced line and why).

Prices are dated observations. When retail prices move to Pricebook proposals (#48), these should move with them instead of staying in the item.

### Build model assumptions

- **Platform power allowance is an estimate:** 75 W desktop, 150 W workstation, 150 W server, for board, DRAM, storage, fans and NIC. It is an engineering allowance, not a measurement or a vendor figure. Power demand = GPU board power + CPU TDP × count + allowance, compared with the PSU's continuous rating at the build's input voltage.
- **Headroom under 10% is `conditional`,** not valid: CPU package power limits (PPT) are unpublished in these records and GPU transients are not modeled.
- **RTX 5090 FE is priced at its $1,999 launch MSRP** (NVIDIA newsroom), because the store pages failed to give a current price. Builds with it are `complete_reference`, not `complete`.
- Peak DRAM bandwidth = populated channels × MT/s × 8 bytes: theoretical, not sustained. The memory rate is the minimum of the module rating and every applicable CPU and board table row (never an XMP/EXPO row). When the board publishes no non-OC table, the CPU vendor's rate is used and a non-blocking unknown says so.
- PCIe one-way bandwidth = lanes × {Gen3 8, Gen4 16, Gen5 32} GT/s × 128/130 ÷ 8, before transaction overhead.
- Inch-defined board sizes are compared with the case limit with 1 mm tolerance (305 vs 304.8 mm).
- Prebuilt systems are one price line; their GPUs, CPUs and memory are never priced again. Host DIMM population and PSU redundancy of the Supermicro server were not captured, so its host bandwidth and usable power stay unknown.

## Rights

- These are individual facts with a citation for each one, entered by hand at low volume. No manuals, page copies or third-party database contents are in this repository.
- Vendor terms limit reuse of their materials: Intel's terms (section 4.1.14) bar automated scraping; AMD's and NVIDIA's terms are for personal/non-commercial use and do not permit scraping; ASUS's terms (section 1.8.4) bar bulk extraction and redistribution. That is why the data stores facts with citations and does not mirror pages or manuals. Whether facts with citations are fine for commercial use is an open legal question, not settled here.
- Sources that forbid this use (PCPartPicker, ServeTheHome, PassMark and similar) were not used.

## Large and raw source material

Manual PDFs, raw page captures and bulk samples stay **out of git**. They will be stored in a Cloudflare R2 bucket later. Each record cites the vendor URL now; an R2 object key and content hash can be added to its provenance once the bucket exists. The validator rejects files other than `.json` and `.md` here, and any file over 256 KiB.

## Known gaps

- **Unknown, not guessed (1,003 facts).** The largest: CPU `avx_vnni` (65 of 72), `ppt` (60; AMD pages list TDP only), `launch_price` (32); desktop-board `networking` (47 of 50, not transcribed) and `price` (34); every workstation/server board `price` (43 of 43, no vendor list price), `numa_notes` (37), `memory.mrdimm` (35), `max_gpus_double_width` (35), `bifurcation` (28); system `configuration.psu` (18 of 27); GPU `memory_bandwidth_gbs` and the price of the RTX 3090 and RTX PRO 6000 Server Edition.
- **`launch_price` still to be split (32 CPU records).** The records read on 2026-12-03 and not changed since carry the product page's price of that day in `launch_price`. Ten records use the split into `launch_price` and `vendor_price_guidance` so far.
- **Reference-build blocking unknowns** (why 7 builds are `conditional`): b02 power headroom 7%; PX-2200 12V-2x6 cable power class unpublished (b04, b05); TRX50 SAGE "4-pin to 24-pin" and MZ33-AR1 "6-pin ATX 12V" connectors with no PSU-side mapping; no case or CPU cooler selected for the server builds (b06, b07, b08, b12).
- **Server memory speeds "to be validated."** ASRock Rack manuals for GENOAD8X-2T/BCM, GENOAD8UD-2T, GENOAD8UD-2T/X550, TURIND8X-2T/500W, SIENAD8-2L2T, SPC741D8-2L2T/BCM, SPC741D8-2T/BCM, W890-WS, W890D8-2L2T and ROMED8-2T mark their memory speed tables as not yet validated by the vendor.
- **Supermicro X13DEG-QT:** channel wiring per socket is unknown; the spec page lists both 1DPC and 2DPC maxima and the manual was not retrieved.
- **Board dimensions from the ATX standard size** (`inferred`) for four ASRock boards; see SPOTCHECKS.md.
- **AMD Ryzen AI Max+ 395 `memory_channels`** is unknown: AMD states "256-bit LPDDR5x" with no channel count.
- **Systems with no recorded price:**

| System | Page | Why |
|---|---|---|
| Framework Desktop (Ryzen AI Max+ 395) | https://frame.work/products/desktop | frame.work returned HTTP 403/408 on 2026-12-03 |
| Lambda Vector / Vector Pro | https://lambda.ai/gpu-workstations/vector-pro | no price in page text (quote/configure flow) |
| Exxact Valence workstations | https://configurator.exxactcorp.com/configure/VWS-172109266 | configurator shows option deltas only; the total is rendered by script |
| Lenovo ThinkStation PGX / P8 | https://www.lenovo.com/us/en/p/30KL000EUS | 403 / empty render |
| Acer Veriton GN100 | https://store.acer.com/en-us/veriton-ai-mini-workstation-vgn100-ud11 | store page returned an empty render |
| HP Z8 Fury G5 / Z towers with RTX PRO | https://www.hp.com/us-en/shop/custom/hp-z8-fury-g5-tower-workstation-customizable-intel-xeon-w9-3595x-64gb-ram-512gb-ssd-3F0P6AV_191703 | configurator page empty; request hung |
| Dell Pro Max Tower T2 with RTX PRO GPU | https://www.dell.com/en-us/shop/workstations/spd/dellpromaxtowert2fct2250 | default config (Core Ultra 5 235, 8 GB, integrated graphics, $1,476) is not an AI build; the GPU-configured price needs interactive configuration |
| Puget T121-L / T131-XL / T142-XL | https://www.pugetsystems.com/workstations/threadripper-pro/ | "Price as Configured" ($9,947.72 / $10,417.61 / $15,744.02) is shown without the configured CPU/GPU/RAM, so not recorded |
| Gigabyte AI TOP ATOM | https://www.newegg.com/gigabyte-atagb10-9001-thin-client/p/N82E16859252082 | only a third-party retailer listing; no vendor store price found |

## Validation

```bash
python scripts/validate_proposed.py
python scripts/check_builds.py
```

Standard library only (Python 3.11+); CI runs both on every pull request.

`validate_proposed.py` checks the envelope, ids (pattern, uniqueness, file name), `YYYY-MM-DD` dates, the `basis` vocabulary, that every `published` or `inferred` fact has an HTTP(S) `source_uri` listed in `provenance`, v1 `verification_status` values, `cpu_ref` and offer `item_ref` links, offer price shape, that numeric fact values are finite and not negative (and above 0 when the fact's declared unit is in `POSITIVE_UNITS`), that price amounts are finite, above 0 and in USD, that every `.json` file sits in a kind directory, duplicate JSON keys, and file types and sizes. It does not fetch sources or check that a fact is right.

`check_builds.py` resolves every build reference to a record of the expected kind, recomputes each build from its component records and fails if a stored `derived`, `validity`, `price` or `provenance` block differs. The recomputation checks socket, CPU support list and board TDP limit; module type, slot count, balanced population, DIMMs per channel and rate-row match (DPC, DIMM count, ranks, no overclock rows); board maximum capacity; slot lane conditions, disabled slots and CPU-lane budget; GPU slot spacing, case expansion slots, passive GPUs in a tower, board, GPU and PSU size against the case, cooler socket, height and radiator mount; PSU rating at the input voltage, the GPU vendor's minimum system PSU, power demand and headroom, 12V-2x6 and PCIe cable allocation, and board 24-pin, EPS and PCIe auxiliary connectors. It then asserts these fixtures (some on modified copies of a build):

1. **M.2 lane steal:** populating ProArt M.2_2 drops the second CPU slot from x8 to x4 (b03 vs the same build without M.2_2); on the Crosshair Hero, M.2_2 disables PCIEX16_2 and the build is invalid.
2. **Chipset x4 ≠ CPU x16:** a GPU in the ProArt chipset `PCIEX16(G4)` slot is Gen4 x4 behind the chipset, `counts_as_cpu_x16: false`, kept out of `cpu_direct_gpu_lanes`, with a warning, although the slot is x16 mechanically.
3. **8 vs 12 channels = 2/3:** the 8-channel TURIND8X gives exactly 2/3 of the 12-channel H14SSL-N's peak bandwidth with the same EPYC 9555, module and rate; twelve DIMMs on the 8-slot board are invalid.
4. **2DPC lowers MT/s:** MZ33-AR1 runs 4000 MT/s at 2DPC vs 5200 at 1DPC, and a 1DPC row is rejected for a 2DPC population; AM5 runs 3600 with four DIMMs vs 5600 with two.
5. **Shared memory is not double counted:** Strix Halo totals 128 GB (not 128 + 96), DGX Spark 128, Mac Studio 96.
6. **PSU failures:** two RTX 5090s on an HX1000i fail on wattage and on connectors; b14 fails on wattage; the PX-2200 has no rating at 115 V; the TURIND8X needs 3 EPS cables and the HX1000i ships 2.
7. **Spacing and case fit:** b14 (3-slot clearance), b04 with RTX 3090 FEs and b05 with passive Server Edition cards fail; the HX1500i (200 mm) does not fit the 3500X (180 mm).
8. **Named unknowns:** b01 without a case is conditional, with price `partial` and "case: not selected"; unpriced boards and the RTX 3090 appear in `price.missing` with a `null` total.
9. **Prebuilt billed once:** the Supermicro server is one price line ($131,737.10) with 384 GB VRAM.

After changing a component record or a build's inputs, run `python scripts/check_builds.py --write` and commit the regenerated blocks.
