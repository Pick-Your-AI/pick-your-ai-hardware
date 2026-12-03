# Proposed PC build records: CPUs, motherboards, systems

**Status: draft.** `cpu`, `motherboard` and `system` are **proposed kinds**. They are not in the shared contract (`contracts/v1` in [pick-your-ai-research](https://github.com/Pick-Your-AI/pick-your-ai-research)), so these files are not v1 `CatalogItem`s and the research validators do not cover them. Adding the kinds is internal-discussion #45; contract changes go through research #40. Field names here are input to that proposal, not a decision. Once the kinds are accepted, the records get converted to the accepted shape.

| Directory | Records | What |
|---|---|---|
| `cpu/` | 72 | AMD (45: EPYC 9005/9004/8004/4005, Threadripper and Threadripper PRO 7000/9000, Ryzen 9000, Ryzen AI Max 300), Intel (20: Xeon 6, Xeon W, Core Ultra Series 2), Apple (7: M5 Pro/Max/Ultra and M6 SoCs) |
| `motherboard/` | 93 | 50 desktop boards (ASUS 22, MSI 13, ASRock 8, GIGABYTE 7: AM5, LGA1851, AM4, LGA1700) and 43 workstation/server boards (Supermicro 12, ASRock Rack 12, Gigabyte 9, ASUS 7, ASRock 3: SP5, sTR5, LGA4677, LGA4710, SP6, SP3) |
| `system/` | 36 | 27 priced prebuilt systems (small AI PCs on GB10, Ryzen AI Max+ 395 and Apple silicon; workstations) and 9 link-only records |

Snapshot: everything was checked on **2026-12-03**. [SPOTCHECKS.md](SPOTCHECKS.md) has the same-day spot checks (0 mismatches).

## How the data was collected

By hand, one product at a time, from vendor pages and official vendor PDF manuals:

- **CPUs:** AMD product pages, Intel ARK pages (opened one at a time at low volume) and Apple tech-specs pages.
- **Motherboards:** the vendor's user or server manual (cited to the page) plus the vendor product page. Slot spacing and GPU fit were measured from the manual's layout drawing and marked `inferred`.
- **Systems:** first-party store or vendor configuration pages, with the price shown on the check date.

No third-party spec or price database was used or copied.

## Record shape

One JSON file per record, named `<id>.json`. The envelope follows the v1 `CatalogItem` where it can:

| Field | Meaning |
|---|---|
| `schema_version` | `proposed-0.1`, so nothing mistakes these for v1 `1.0.0` items |
| `contract_status` | always `proposed` |
| `id` | v1 id pattern `^[a-z][a-z0-9._:-]{2,119}$`, unique across all three kinds |
| `kind` | `cpu`, `motherboard` or `system` (proposed) |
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

Counts: 5,265 facts, 3,824 `published`, 426 `inferred`, 1,015 `unknown`.

### Kind conventions

**cpu**

- `part_class` is `cpu`, or `soc` for the Apple parts with integrated GPU and unified memory. Unified-memory fields depend on #46.
- `pcie_lanes_cpu_*` are CPU-native lanes only. Chipset lanes are not counted.
- `memory_speed_by_population` is the vendor-stated maximum per DIMM population, never XMP/EXPO. AMD Ryzen pages state speed by DIMM count × rank. EPYC and Threadripper pages state a single "up to" speed. Intel ARK states a speed per memory type only (no DPC or rank table), so those rows have `dimms_per_channel: null`.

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

Prices are dated observations. When retail prices move to Pricebook proposals (#48), these should move with them instead of staying in the item.

## Rights

- These are individual facts with a citation for each one, entered by hand at low volume. No manuals, page copies or third-party database contents are in this repository.
- Vendor terms limit reuse of their materials: Intel's terms (section 4.1.14) bar automated scraping; AMD's and NVIDIA's terms are for personal/non-commercial use and do not permit scraping; ASUS's terms (section 1.8.4) bar bulk extraction and redistribution. That is why the data stores facts with citations and does not mirror pages or manuals. Whether facts with citations are fine for commercial use is an open legal question, not settled here.
- Sources that forbid this use (PCPartPicker, ServeTheHome, PassMark and similar) were not used.

## Large and raw source material

Manual PDFs, raw page captures and bulk samples stay **out of git**. They will be stored in a Cloudflare R2 bucket later. Each record cites the vendor URL now; an R2 object key and content hash can be added to its provenance once the bucket exists. The validator rejects files other than `.json` and `.md` here, and any file over 256 KiB.

## Known gaps

- **Unknown, not guessed (1,015 facts).** The largest: CPU `avx_vnni` (65 of 72), `ppt` (60; AMD pages list TDP only), `launch_price` (30); desktop-board `networking` (47 of 50, not transcribed) and `price` (34); every workstation/server board `price` (43 of 43, no vendor list price), `numa_notes` (37), `memory.mrdimm` (35), `max_gpus_double_width` (35), `bifurcation` (28); system `configuration.psu` (18 of 27).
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
```

Standard library only (Python 3.11+); CI runs it on every pull request. It checks the envelope, ids (pattern, uniqueness, file name), `YYYY-MM-DD` dates, the `basis` vocabulary, that every `published` or `inferred` fact has an HTTP(S) `source_uri` listed in `provenance`, v1 `verification_status` values, `cpu_ref` links, duplicate JSON keys, and file types and sizes. It does not fetch sources or check that a fact is right.
