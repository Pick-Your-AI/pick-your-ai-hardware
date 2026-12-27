# Accelerator vendor records: AMD, Intel, Apple, NVIDIA unified-memory parts, edge devices

**Status: draft, proposed records.** These are not v1 `CatalogItem`s. They use the same envelope and fact shape as `catalog/proposed/` in [hardware PR #2](https://github.com/Pick-Your-AI/pick-your-ai-hardware/pull/2) (`schema_version: proposed-0.1`, one fact object per value with `source_uri`, `locator`, `checked_at` and `basis`), so the two sets can merge later. Every record also carries a generated **v1 projection**. The projection is either a spec that passes the frozen `contracts/v1` `spec_accelerator` definition, or the list of reasons it can't be one yet.

These vendor records distinguish accelerators, integrated GPUs and edge devices. The hardware catalog owns the records and system relationships. Shared contract amendments go through research #40.

Snapshot: every fact was read on **2026-12-03** from the manufacturer's own pages, PDFs or documentation (see [Sources](#sources)). No third-party spec database or retailer was used.

## Records

| Record | Vendor | Form | Memory kind | Device memory | Native backends | v1 projection |
|---|---|---|---|---|---|---|
| `amd-radeon-ai-pro-r9700` | AMD | PCIe card | dedicated | 32 GB GDDR6 | rocm | **eligible** |
| `amd-radeon-rx-9070-xt` | AMD | PCIe card | dedicated | 16 GB GDDR6 | rocm | **eligible** |
| `amd-instinct-mi355x` | AMD | OAM module | dedicated | 288 GB HBM3E | rocm | blocked: int4 unstated, tf32 conflict |
| `amd-radeon-8060s-ryzen-ai-max-395` | AMD | SoC-integrated | unified | none (shares the SoC's pool, max 128 GB) | rocm | blocked: unified, precision |
| `intel-arc-pro-b60` | Intel | PCIe card | dedicated | 24 GB GDDR6 | oneapi, openvino | blocked: precision (only FP32 and INT8 are B60-specific) |
| `intel-arc-b580` | Intel | PCIe card | dedicated | 12 GB GDDR6 | oneapi, openvino | blocked: fp32 and fp8 unstated |
| `intel-gaudi-3-hl-338` | Intel | PCIe card | dedicated | 128 GB HBM2E | intel_gaudi | blocked: int4 unstated |
| `apple-m5-max-40c-gpu` | Apple | SoC-integrated | unified | none (pool 48/64/128 GB) | metal | blocked: unified, no precision published |
| `apple-m5-ultra-80c-gpu` | Apple | SoC-integrated | unified | none (pool 256/512 GB) | metal | blocked: unified, no precision published |
| `nvidia-gb10-gpu` | NVIDIA | SoC-integrated | unified | none (pool 64/128 GB) | cuda | blocked: unified, precision |
| `nvidia-jetson-agx-thor-t5000` | NVIDIA | module (SoM) | unified | none (pool 128 GB) | cuda | blocked: unified, precision |
| `nvidia-jetson-agx-orin-64gb` | NVIDIA | module (SoM) | unified | none (pool 64 GB) | cuda | blocked: unified, precision |
| `nvidia-jetson-orin-nano-8gb` | NVIDIA | module (SoM) | unified | none (pool 8 GB) | cuda | blocked: unified, precision |
| `hailo-10h-m2` | Hailo | M.2 module | dedicated | 4 or 8 GB LPDDR4/4X (no per-size part number) | hailort | blocked: memory not a single value, precision |
| `asus-ugen300-usb-8g` | ASUS | USB device | dedicated | 8 GB LPDDR4 | hailort | blocked: inferred backend, precision (INT4/INT8 only) |
| `hailo-8-m2` | Hailo | M.2 module | on-chip only | 0 (no external DRAM) | hailort | blocked: no DRAM, inferred backend, precision |
| `google-coral-usb-accelerator` | Google | USB device | on-chip only | none stated | edgetpu | blocked: no DRAM, precision, lifecycle unknown |

8 dedicated, 7 unified, 2 on-chip only. 2 records project to valid v1 accelerator specs. The validator's `--emit-v1` writes them as `CatalogItem`s, and both pass `contracts/v1/reference/validate_payload.py` against `catalog-item.schema.json`. The other 15 stay proposed, and each one's `v1_projection.blockers` says why.

## What kind of entity each record is

One record = **one physical compute device** (`kind: accelerator`, the v1 kind). The record says what kind of memory the device uses and what form it ships in:

- `memory_kind`
  - `dedicated`: the device has its own DRAM/HBM (`memory_gb`). This is what v1 `vram_gb` means.
  - `unified`: the device shares one pool with a CPU. The record has **no** `memory_gb`. It has a `shared_pool` that names the record that owns the pool, plus any vendor-stated GPU allocation limit (for example AMD's 96 GB Variable Graphics Memory on a 128 GB Ryzen AI Max+ 395).
  - `on_chip_only`: there is no device DRAM (Hailo-8, Coral). Reading 0 GB as a memory capacity would be wrong, so these never project to v1.
- `physical_form`: `pcie_card`, `oam_module`, `m2_module`, `usb_device`, `soc_integrated`, `som_module`.

What is **not** an accelerator record:

- **SoCs (CPU side):** Ryzen AI Max+ 395 and Apple M5 Max/Ultra are `cpu` records in PR #2. They own the unified pool and the CPU facts. The accelerator record covers only the GPU and points to them.
- **Systems:** DGX Spark, GB10 OEM boxes, Mac Studio, Strix Halo mini PCs and Jetson developer kits are systems (#45). They contain a device and should reference its accelerator record (`accelerator_ref`) instead of restating its specs.
- **compute_profile:** a rentable host SKU (v1 `compute_profile`) is a separate entity that points to an accelerator. None is added here.

## No double counting

1. **A unified pool is counted once.** It belongs to the SoC record (PR #2 `cpu/…`), or, when no SoC record exists (GB10, Jetson modules), to the accelerator record itself (`shared_pool.owner.id` = own id). The validator rejects `memory_gb` on a unified record and requires a crosswalk link to the owner. GPU allocation limits (VGM 96 GB, the 112 GB "total graphics memory") are parts of the pool, never added to it. This matches PR #2's build rule: Strix Halo is 128 GB, not 128 + 96.
2. **One device, one record.** [crosswalk.json](crosswalk.json) maps each record to the identities in PR #2, website PR #365 and research. The validator fails if a `same_device` or `contains_device` identity maps to two records, or if a record is missing from the crosswalk.
3. **Existing research identities are not recreated.** `amd-mi300x` stays note-only in research `gpu-compute.md`. The MI355X record is its successor, and it is blocked for the same incomplete-precision reason.
4. **Partner variants are not separate records** unless memory differs. The Arc Pro B60 is sold only as partner cards ("Intel version not available for purchase"), so one record holds the Intel reference specification.

## Precision gate

Frozen v1 compares `/spec/precisions` directly with the model's selected precision, so an omitted value reads as *unsupported* (research `gpu-compute.md`, "Incomplete precision intake correction"). Each record therefore assesses **all seven** v1 values (`fp32 tf32 bf16 fp16 fp8 int8 int4`) as `supported`, `excluded` or `unstated`. A record projects to v1 only when every value is settled by a **published** vendor statement. Inferences do not count. For example, the Xe2 data-type list in the B580 deck is not a B60 statement, and MI355X TF32 is "software emulation" on the product page but "supported" in ROCm's CDNA4 table.

The R9700 and RX 9070 XT pass. Their product pages give FP32, FP16, FP8, INT8 and INT4 rates. AMD's ROCm precision page marks RDNA4 BF16 supported and TF32 unsupported.

## Reconciliation with existing work

| Source | What it has | How it's handled here |
|---|---|---|
| [hardware PR #2](https://github.com/Pick-Your-AI/pick-your-ai-hardware/pull/2) @ `27969803` | `cpu/` Ryzen AI Max+ 395 and Apple M5 records; GB10 and Strix Halo systems; NVIDIA-only `gpu/` | Same fact shape. Integrated GPUs point to the `cpu/` records as pool owners, and systems are crosslinked (`contains_device`). Separate path, so PR #2's validator (`KINDS`) is untouched. |
| [website PR #365](https://github.com/Pick-Your-AI/pick-your-ai-website/pull/365) @ `c920729b` | builder options `strixhalo`, `m5max`, `studiom5u`, `dgxspark` (`memory: unified`, `unifiedGb`, `gpuShare 0.75`), `onprem.json` `nvidia-dgx-spark` | Crosslinked. The builder's `gpuShare 0.75` matches AMD's 96 of 128 GB VGM statement, now cited to AMD. `studiom5u` doesn't pin a GPU core count, so it is only `related_note`. |
| [research PR #533](https://github.com/Pick-Your-AI/pick-your-ai-research/pull/533) @ `9e5f8c17` | Strix Halo contributor measurements (Vulkan), note-only | Linked as `related_note`. Measurements stay out of the catalog record, and the spec values come from AMD's pages. |
| research main `edge-attachable-accelerators.md` | Hailo-10H, UGen300, Coral evidence; it recommends dedicated-memory edge accelerators with a host-link field | Implemented as proposed records with `memory_kind` and `host_interface`. Coral's datasheet now says nothing about memory, and its availability is unknown. |
| research main `gpu-compute.md` | `amd-mi300x` note-only; "unified memory must not be relabelled VRAM" | Enforced by the validator. MI300X is not duplicated. |

### Defect found in PR #2

`cpu/amd-ryzen-ai-max-395.json`: `pcie_version` reads "PCIe 4.0" (`published`), but `pcie_lanes_cpu_gen5` is `inferred` from "page gives version 'PCIe 5.0'". AMD's product page says **PCIe 4.0** (rechecked 2026-12-03). The Gen5 lane count should be 0 or `unknown`. This patch doesn't touch PR #2; it is reported to its owner.

## vNext proposal for #46 (not a v1 change)

The fields these records needed and v1 lacks, as input to #46 and research #40:

| Proposed field | Why | Migration impact on v1 data |
|---|---|---|
| `memory_kind` (`dedicated`/`unified`/`on_chip_only`) | v1 `vram_gb` can't represent shared or no device memory | Additive. Existing v1 accelerator items are all `dedicated`, so they default to it with no rewrite. |
| `shared_pool {owner_ref, capacity_gb_options, gpu_allocatable_max_gb}`; `vram_gb` optional when unified | Unified devices (Strix Halo, Apple, GB10, Jetson) | `vram_gb` stops being unconditionally required. Readers that assume it is present (the capacity estimator, `rule.precision.accelerator` neighbours) need a branch. This is a breaking change for strict v1 consumers, so it needs a v2 or a versioned extension. |
| `host_interface {bus, gen, lanes, gbps}` | USB and M.2 devices; v1 `interconnect` has no `usb` | Additive. The `interconnect` enum could gain `usb`, an enum widening that strict validators reject. |
| backend values `vulkan`, `openvino`, `intel_gaudi`, `hailort`, `edgetpu` | v1 maps them all to `other`, so a build can't check a backend match | Enum widening. Existing items keep their values. |
| precision values `fp4`, `mxfp4`, `fp6` | MI355X, GB10 and Thor publish FP4 as their headline figure | Enum widening. |
| per-value precision assessment (`supported`/`excluded`/`unstated`) | the evaluator reads omission as unsupported | Additive. A reader that sees `unstated` returns `unknown` instead of `fail`. This is the COMPUTE-02 unknown handling research already proposed. |

## Validation

```bash
python scripts/validate_accelerator_vendors.py                 # records, crosswalk, projections
python scripts/validate_accelerator_vendors.py --write         # regenerate v1_projection after editing facts
python scripts/validate_accelerator_vendors.py --emit-v1 OUT   # v1 CatalogItems for eligible records
python -m unittest discover -s tests -v
```

Standard library only (Python 3.11+). The checks cover:

- envelope, ids and the `YYYY-MM-DD` dates;
- the fact shape, with every cited source listed in `provenance`;
- every `published` fact citing the vendor's own domain;
- the memory-kind rules;
- the full precision assessment;
- `v1_projection` drift;
- a stdlib re-statement of the frozen `spec_accelerator`;
- crosswalk completeness and double counting.

## Sources

Official hosts, per vendor. Every URL is listed in each record's `provenance`.

- **AMD:** amd.com product pages, ir.amd.com press releases, AMD blogs, rocm.docs.amd.com (compatibility matrix, system requirements, precision support).
- **Intel:** intel.com ARK, download.intel.com datasheets and decks, cdrdv2-public.intel.com Gaudi 3 white paper and product brief, docs.habana.ai support matrix.
- **Apple:** apple.com tech-specs pages and the 2026-03 and 2026-08 newsroom posts.
- **NVIDIA:** nvidia.com product pages, the GB10 whitepaper, developer.nvidia.com/embedded/jetpack, and dam-cdn.nvd.orangelogic.com (NVIDIA's asset host, which the nvidia.com "View Datasheet" links point to).
- **Hailo:** hailo.ai product pages and the Hailo-10H M.2 product brief.
- **ASUS:** asus.com UGen300 tech specs.
- **Google:** developers.google.com/coral, and gweb-coral-full.uc.r.appspot.com (Google's archive of coral.ai, where coral.ai's own redirects go).

## Known gaps

- **Lifecycle:** `active` is `inferred` from a live product page on every record. No vendor publishes a lifecycle field. The v1 `status` of the two eligible records comes from this inference.
- **No dense GB10 FP4 figure, no Apple TOPS or precision statements.**
- **Hailo-10H:** no per-memory-size part number, so `memory_gb` stays `unknown` (options [4, 8]).
- **Coral first generation:** no official availability statement.
- **Not recorded:**
  - AMD XDNA NPU (50 TOPS, on the 395);
  - Apple M5 Pro and the M5 Max 32-core / M5 Ultra 64-core GPUs;
  - Intel Gaudi 3 HL-325L OAM, Arc Pro B50, Hailo-8L, Coral M.2;
  - MI350X (1000 W sibling of the MI355X).
- **Vulkan on Strix Halo:** used in PR #533, but no AMD source was collected, so the record lists only `rocm`.
- **Prices:** launch prices are recorded only where the vendor states one (R9700 $1,299 as of 2025-10-01, RX 9070 XT $599, Arc B580 $249). Retail prices belong to #48.
