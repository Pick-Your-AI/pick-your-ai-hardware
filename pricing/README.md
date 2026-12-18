# Hardware price observations

**Proposed observations.** The target list follows [Research catalog proposals at `713d2206`](https://github.com/Pick-Your-AI/pick-your-ai-research/tree/713d22060594552e6d541aa086af9079e22427d0/catalog/proposals). The export command produces a v1 Pricebook for review. Research #40 owns contract changes.

| File | What |
|---|---|
| `observations/*.json` | observation ledgers (`proposed-0.1`), one entry per observed price or confirmed absence |
| `coverage.json` | the 18 versioned targets (16 accelerators, 2 compute profiles) and references to merged pricebooks and board records |
| `../scripts/pricing.py` | validate, coverage report, v1 export, cross-check against external pricebooks |
| `../tests/test_pricing.py` | unit tests (stdlib `unittest`) |

## Commands

```bash
python scripts/pricing.py validate
python scripts/pricing.py coverage            # exits 1 on any gap
python scripts/pricing.py export --out /tmp/pricebook.json
python scripts/pricing.py crosscheck ../pick-your-ai-research/pricing/proposals/t2-accelerator-retail-2026-12-03.json ../pick-your-ai-research/pricing/proposals/t2-compute-gpu-hour-2026-12-03.json
python -m unittest discover -s tests -v
```

Standard library only, Python 3.11+. CI runs validate, coverage and the tests.

`crosscheck` checks the `research-pr-532` references, not the `hardware-pr-2` board records. Supply the Research pricebooks from the revision you want to check. Keep the repository-relative paths listed in `coverage.json`, including `pricing/proposals/`. Each named file must match exactly one input. Each referenced rate ID must occur exactly once in that file. A row in another file cannot satisfy the reference. A reference without a file or rate ID is reported, never matched. The command checks local files, not their Git revision.

## Observation kinds

Each kind means one thing, so a launch price never gets mistaken for a shelf price, and a missing price never turns into zero.

| `kind` | `price` | `unit` | Meaning |
|---|---|---|---|
| `retail_offer` | required | `card` | advertised price as displayed at `observed_at`, with location, currency and any known tax or shipping terms recorded per seller. Not a completed sale. Also needs `seller_type` (`retailer_first_party`, or `marketplace_third_party` when someone other than the site operator sells it), `condition` (`new`, or `not_stated` when the page says nothing; used, refurbished and open-box are out of scope) and `seller_sku` when shown |
| `launch_msrp` | required | `card` | manufacturer launch price from a first-party announcement (`announced_on`). Not a current price and not seen at a retailer |
| `unavailable` | `null` | `card` | a retailer was checked and showed no buyable price (`not_listed`, `call_for_price`, `discontinued`). A price that appears only in page markup goes in `conditions`, never in `price` |
| `instance_hour` | required | `instance_hour` | published on-demand rate for a whole instance, with `gpus_per_instance`. That count must equal the profile's `accelerator_count` |

Per-GPU-hour is never stored. `export` computes it as instance-hour ÷ `gpus_per_instance`, exactly, to at most 12 decimal places, and labels it DERIVED when the instance has more than one GPU. Every entry records `region`, a `seller` (name and domain), an https `source_uri`, a `locator` (where on the page the value or absence was read) and a UTC `observed_at`.

## Coverage (2026-12-04)

| Accelerator | Retail / street | Launch MSRP |
|---|---|---|
| A100 80GB | $16,535.00, SabrePC, PCIe board MPN 900-21001-0020-100, out of stock, condition not stated (this PR). Unavailable: Central Computer "Call for Price"; CDW not listed (this PR) | none: data-center part, no NVIDIA list price |
| GeForce RTX 4090 | INR 286,395.00 at EliteHubs in India for the PNY VCG409024TFXPB1, listed out of stock. Central Computer, CDW and Dell had no priced US listing in these observations. | $1,599, 2022-09-20 (this PR) |
| GeForce RTX 5090 | $6,999.99, out of stock (#532) | $1,999 (hardware PR #2, FE record) |
| GeForce RTX 5080 | $1,999.99 (#532) | $999 (this PR) |
| GeForce RTX 5070 Ti | $1,299.99 (#532) | $749 (this PR) |
| GeForce RTX 5070 | $899.99 (#532) | $549 (this PR) |
| GeForce RTX 5060 Ti 16GB | $789.99 (#532) | $429 (this PR) |
| GeForce RTX 5060 Ti 8GB | $519.99 (#532) | $379 (this PR) |
| GeForce RTX 5060 | $489.99 (#532) | $299 (this PR) |
| L40S | $10,497.99, CDW (#532) | none: data-center part |
| RTX PRO 2000 / 4000 / 4000 SFF / 5000 48GB / 5000 72GB | #532 (Central Computer) | none found on NVIDIA pages |
| RTX PRO 6000 Blackwell Workstation | $14,999.99, Central Computer (#532); $17,135.99, CDW (hardware PR #2) | none found on NVIDIA pages |

| Compute profile (us-east-1, On-Demand Linux) | Instance-hour | GPUs | Per-GPU-hour |
|---|---|---|---|
| `aws-ec2-g6e-xlarge-us-east-1` (1× L40S) | $1.861 | 1 | $1.861 (same thing) |
| `aws-ec2-p4de-24xlarge-us-east-1` (8× A100 80GB) | $27.44705 | 8 | $3.43088125 (**derived**) |

AWS source: the immutable Price List URL for offer version `20261203190139` (https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2/20261203190139/us-east-1/index.csv, published 2026-12-03T19:01:39Z, effective 2026-12-01 per the version index), read 2026-12-04T00:43:28Z. The `current/` alias gave the same rates at 00:33:23Z. These are the same amounts as research #532's `gpu_hour` rates (offer version `20261201195509`), so `crosscheck` passes.

Retail offers use each seller's displayed currency. The EliteHubs RTX 4090 listing in India shows INR; it does not establish tax or shipping charges. See each observation for its region and terms. An offer records one seller's listed price at one time. It does not establish general availability, the lowest price or a completed sale. "Unavailable" means only that the named retailer showed no buyable price. Nothing was bought and no quotes were requested. Retailers that refused automated reads (Newegg, B&H, Micro Center, ServerSupply, ServerOrbit, The Server Store, DirectMacro: HTTP 403 on 2026-12-04) were skipped and not worked around.

### Unverified leads

`coverage.json` `unverified_leads` lists offers that someone reported but that this tooling could not read. They never count as coverage. Recording one as an observation requires reading the page and capturing seller, seller type, SKU, condition and time.

| Item | Reported | Why not recorded |
|---|---|---|
| A100 80GB PCIe | ServerSupply, USD 25,775.00, "brand new", NVIDIA 900-21001-0020-100 | HTTP 403; automated fetch refused |
| RTX 4090 (PNY VCG409024TFXPB1 add-in board) | Newegg listing, USD 4,999.00, sold and shipped by marketplace seller Alliance Group (USA), not Newegg | HTTP 403; automated fetch refused |

## Source reconciliation (2026-12-12)

Research [#532](https://github.com/Pick-Your-AI/pick-your-ai-research/pull/532) merged at `ce48ef4e` and includes [#541](https://github.com/Pick-Your-AI/pick-your-ai-research/pull/541) at `68fa601d`. Hardware [#2](https://github.com/Pick-Your-AI/pick-your-ai-hardware/pull/2) merged at `65245410`. The full commits are in `coverage.json`. The observation dates and the two AWS offer versions above remain unchanged.

Merged retail coverage is 14 of 16 accelerators. The two remaining observations are proposals in this draft. SabrePC listed an A100 PCIe board and EliteHubs listed a PNY RTX 4090, both out of stock. Neither listing establishes a buyable price or the total with tax and shipping. The A100 observation applies only to the PCIe SKU. Keep it separate from SXM and cloud pricing. Both AWS profiles have merged GPU-hour rates. The eight-GPU instance is billed as a whole.

Request scope and source-rights review before proposing additional v1 rates. [Research #40](https://github.com/Pick-Your-AI/pick-your-ai-research/issues/40#issuecomment-7644849697) records the recommendation to discuss future contract changes in [draft #538](https://github.com/Pick-Your-AI/pick-your-ai-research/pull/538). Recount the versioned targets if the catalog changes.

## Review notes on the upstream work

- **research #532** has one retail observation for 14 of 16 accelerators and covers both AWS profiles. A100 80GB and RTX 4090 are missing, and it has no MSRPs. Every retail row is `price_type: list`, which v1 allows, but that label can't tell a shelf price from an MSRP: the only distinction is the conditions text. The RTX 5090 row is an out-of-stock list price (all 13 boards were unavailable), and the RTX 5080 row conflicts between markup and visible stock text. The p4de `gpu_hour` is derived (÷8), which the conditions say. The instance-hour price is recorded only in prose.
- **hardware PR #2** has GPU price facts for 5 board records (`nvidia-rtx-5090-fe` launch MSRP, RTX PRO 6000 Workstation and Max-Q CDW offers, with the RTX 3090 and Server Edition unpriced). Its ids are board ids, not the research catalog ids, and only the two crosswalked above match a research target. Its README expects retail prices to move to Pricebook proposals (#48). That move is not done here, to keep this change additive.

## Contract gaps (vNext input for research #40, not a change to v1)

1. **No `instance_hour` meter.** Multi-GPU instances can only be expressed as a derived `gpu_hour`, which is not a purchasable unit. Proposal: add `instance_hour` with an optional `accelerator_count` on the rate. Migration: additive. Existing `gpu_hour` rates stay valid.
2. **`price_type` can't separate observed retail from MSRP.** Proposal: an optional `price_basis` (`observed_offer` | `launch_msrp` | `published_rate` | `derived`). Migration: additive. Readers that ignore it keep today's behavior.
3. **No way to record "checked, no price".** v1 rates need `unit_price`. Proposal: a separate availability observation, outside `rates`, so a missing price never enters arithmetic. Migration: additive, new optional array.
4. **No retailer, availability or vendor effective-date fields.** These are in `conditions` free text today. Proposal: optional `seller`, `availability`, `vendor_effective_at`. Migration: additive.

The frozen v1 export keeps the extra detail in `conditions` and `provenance.notes`.
