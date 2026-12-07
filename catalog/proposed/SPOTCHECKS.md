# Spot checks, 2026-12-03

After hand entry, a sample of records was re-read against the cited source the same day. A match means the stored value equals what the cited page says. This is a source check, not independent verification, so every provenance entry stays `unverified` (the contract v1 meaning).

Totals: 22 of 22 desktop-board facts, 8 of 8 workstation/server-board facts, 8 CPU records and 3 system prices matched. No mismatches.

## Desktop motherboards

Sample: 5 of 50 records (10%), covering all four vendors and AM5, LGA1851 and LGA1700. Each manual PDF was downloaded again from the cited URL and the text on the cited page compared with the record.

| Record | Fact checked | Cited page | Result |
|---|---|---|---|
| asus-rog-crosshair-x870e-hero | memory max 256 GB | p.8 | match |
| asus-rog-crosshair-x870e-hero | M.2_3 enabled (M.2_2 empty) → PCIEX16_1 x8, PCIEX16_2 x4 | p.8 | match |
| asus-rog-crosshair-x870e-hero | 2 × 8-pin +12V CPU | p.11 | match |
| asus-rog-crosshair-x870e-hero | ATX 30.5 × 24.4 cm | p.13 | match |
| msi-mpg-x870e-carbon-wifi | CPU lane table: x16, or PCI_E1 x8 + PCI_E2 x4 + M2_2 x4 (not x8/x8) | p.21 | match |
| msi-mpg-x870e-carbon-wifi | memory max 256 GB | p.17 | match |
| msi-mpg-x870e-carbon-wifi | 2 × 8-pin +12V + 1 × 8-pin PCIe | p.19 | match |
| msi-mpg-x870e-carbon-wifi | 244 × 305 mm | p.20 | match |
| gigabyte-b850-ai-top | PCIEX8 is CPU PCIe 5.0 x8 | p.9 | match |
| gigabyte-b850-ai-top | populating PCIEX8 drops PCIEX16 to x8 | p.9 | match |
| gigabyte-b850-ai-top | ECC and non-ECC UDIMM listed | p.8 | match |
| gigabyte-b850-ai-top | ATX 30.5 × 24.4 cm | p.11 | match |
| asrock-z890-taichi | only one CPU x16 slot (PCIE1, x16 mode) | p.6 | match |
| asrock-z890-taichi | x8/x8 or x8/x4/x4 only with a riser card | p.6 | match |
| asrock-z890-taichi | PCIE2 occupied → M2_4 disabled | p.6 | match |
| asrock-z890-taichi | max 256 GB | p.6 | match |
| asus-pro-ws-w680-ace | ECC DDR5-4800 | p.7 | match |
| asus-pro-ws-w680-ace | 2 × PCIe 5.0 x16 (x16 or x8/x8) | p.7 | match |
| asus-pro-ws-w680-ace | 2 × chipset PCIe 3.0 x16 slots at x4 | p.7 | match |
| asus-pro-ws-w680-ace | 1 × 8-pin + 1 × 4-pin +12V | p.9 | match |

Prices fetched again from the same vendor store pages: ROG CROSSHAIR X870E HERO $599.99 and Pro WS W680-ACE $363.99. Both match.

Not covered by this check (measurements and fallbacks, not vendor statements; `slot_spacing`, `max_gpus_double_width` and these `dimensions_mm` facts have `basis: inferred`, and `atx_position` sits inside the slot facts):

- `atx_position`, `slot_spacing` and `max_gpus_double_width` come from measuring the manual layout drawings. Vector layouts (most ASUS and MSI boards, the ASRock Taichi X870E/X670E) were measured from the drawing coordinates. Gigabyte layouts were measured from the labels, which sit about 7.5 mm above each slot, and corrected for that offset. MSI MEG Z890 GODLIKE and ASRock X870 Steel Legend WiFi were read by eye from rendered pages and have lower confidence.
- `dimensions_mm` for ASRock X870E Nova WiFi, X870 Steel Legend WiFi, B850 Steel Legend WiFi and X570 Taichi use the ATX standard size, because the manual only says "ATX" and the vendor page could not be read.

## Workstation and server motherboards

Sample: 8 facts from 6 of 43 records (14%). Each fact was re-read in the vendor source (the vendor PDF re-extracted, or fetched again for X13SWA-TF).

| Record | Fact checked | Source | Result |
|---|---|---|---|
| asrock-rack-turind8x-2t-500w | Only 8 of the 12 SP5 channels are wired (A1, B1, C1, E1, G1, H1, I1, K1) | download.asrock.com/Manual/TURIND8X-2T500W.pdf, PDF p.27 | match |
| asrock-rack-turind8x-2t-500w | SLOT7 shares lanes with 2 MCIO and is set by the PCIE7_MCIO2_SW jumper | same PDF, p.9 | match |
| asus-pro-ws-wrx90e-sage-se | Recommended VGA table: 4-way uses slots 1/3/5/7 | E27563 manual, p.22 | match |
| asus-pro-ws-wrx90e-sage-se | Slot 6 is x8 from G0[0:7] (with redriver) | same manual, p.69 block diagram | match |
| gigabyte-mz33-ar1-rev3 | EPYC 9005 2DPC: 4400 (1R) / 4000 (2R) | server_manual_mz33ar1_e_v3.0.pdf, p.9 | match |
| gigabyte-mz73-lm0-rev3 | Manual p.10 lists the slots as Gen4 x16; the product page lists Gen5 | server_manual_e_mz73lm0_e_v3.0.pdf p.10 vs gigabyte.com MZ73-LM0 rev. 3.x | match: the contradiction is real and noted in the record, which uses the product page |
| asus-pro-ws-trx50-sage-wifi | PCIEX16(G4)_1 runs in x4 mode | E23238 manual, p.9 | match |
| supermicro-x13swa-tf | "six single-slot, four double-slot and two triple-slot GPU cards" | MNL-2444.pdf, fetched again | match |

Not checked: the inferred slot positions taken from layout coordinates or slot numbering, which are not vendor statements.

## CPUs

Re-opened the source page of 8 of 72 records (11%) and compared the stored values with the live page.

| Record | Facts compared | Result |
|---|---|---|
| amd-epyc-9655 | cores 96, threads 192, boost 4.5 GHz, L3 384 MB, TDP 400 W, 12 memory channels | match |
| amd-ryzen-7-9800x3d | cores 8, threads 16, boost 5.2 GHz, L3 96 MB, TDP 120 W, 2 channels | match |
| amd-ryzen-threadripper-pro-9985wx | cores 64, threads 128, boost 5.4 GHz, L3 256 MB, TDP 350 W, 8 channels | match |
| amd-ryzen-ai-max-395 | cores 16, threads 32, boost 5.1 GHz, L3 64 MB, TDP 55 W; memory channels unknown | match (AMD states "256-bit LPDDR5x" and no channel count, so the record keeps it unknown) |
| intel-xeon-6-6767p | cores 64, threads 128, boost 3.9 GHz, 88 PCIe lanes, 8 channels, DDR5-6400 / MRDIMM-8800 | match |
| intel-xeon-w9-3595x | cores 60, threads 120, boost 4.8 GHz, 112 PCIe lanes, 8 channels, DDR5-4800 | match |
| intel-core-ultra-7-265k | cores 20, threads 20, boost 5.5 GHz, 24 PCIe lanes, 2 channels, DDR5-6400 | match |
| apple-m5-ultra-30c-64g | 30-core CPU (10 super + 20 performance), 1.2 TB/s bandwidth, 96 GB base memory | match |

## Systems

Re-opened 3 of 27 priced records (11%).

| Record | Compared | Result |
|---|---|---|
| gmktec-evo-x2-128gb-2tb | price $3,649.99, compare-at $3,999.99 | match |
| hp-zgx-nano-g1n-128gb-2tb | D10NPUT, $5,849.00, 2 TB | match |
| msi-edgexpert-12sus | 4 TB / 128 GB / $8,549.00 in the 12SUS block | match |
