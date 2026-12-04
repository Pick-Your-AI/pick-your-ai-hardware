# Hardware price observations

**Status: proposed.** Dated retail, MSRP and cloud-rate observations for the T2 accelerators and AWS compute profiles in [pick-your-ai-research](https://github.com/Pick-Your-AI/pick-your-ai-research) `catalog/proposals/` (commit `01608126`). This is not a v1 Pricebook. `scripts/pricing.py export` turns it into one, and research #40 owns contract changes.

| File | What |
|---|---|
| `observations/*.json` | observation ledgers (`proposed-0.1`), one entry per observed price or confirmed absence |
| `coverage.json` | the 18 targets (16 accelerators, 2 compute profiles) with exact catalog versions, plus observations other open PRs already hold, by reference |
| `../scripts/pricing.py` | validate, coverage report, v1 export, cross-check against external pricebooks |
| `../tests/test_pricing.py` | unit tests (stdlib `unittest`) |

## Commands

```bash
python scripts/pricing.py validate
python scripts/pricing.py coverage            # exits 1 on any gap
python scripts/pricing.py export --out /tmp/pricebook.json
python scripts/pricing.py crosscheck research-pr532/pricing/proposals/t2-*.json
python -m unittest discover -s tests -v
```

Standard library only, Python 3.11+. CI runs validate, coverage and the tests.

## Observation kinds

Each kind means one thing, so a launch price never gets mistaken for a shelf price, and a missing price never turns into zero.

| `kind` | `price` | `unit` | Meaning |
|---|---|---|---|
| `retail_offer` | required | `card` | price a retailer showed on the page at `observed_at`, new condition, before tax and shipping |
| `launch_msrp` | required | `card` | manufacturer launch price from a first-party announcement (`announced_on`). Not a current price and not seen at a retailer |
| `unavailable` | `null` | `card` | a retailer was checked and showed no buyable price (`not_listed`, `call_for_price`, `discontinued`). A price that appears only in page markup goes in `conditions`, never in `price` |
| `instance_hour` | required | `instance_hour` | published on-demand rate for a whole instance, with `gpus_per_instance`. That count must equal the profile's `accelerator_count` |

Per-GPU-hour is never stored. `export` computes it as instance-hour ÷ `gpus_per_instance`, exactly, to at most 12 decimal places, and labels it DERIVED when the instance has more than one GPU. Every entry records `region`, a `seller` (name and domain), an https `source_uri`, a `locator` (where on the page the value or absence was read) and a UTC `observed_at`.

## Coverage (2026-12-04)

| Accelerator | Retail / street | Launch MSRP |
|---|---|---|
| A100 80GB | **unavailable**: Central Computer "Call for Price", out of stock; CDW not listed (this PR) | none: data-center part, no NVIDIA list price |
| GeForce RTX 4090 | **unavailable**: not listed new at Central Computer or CDW (this PR) | $1,599, 2022-09-20 (this PR) |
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

AWS source: Price List bulk CSV, offer version `20261203190139` (published 2026-12-03T19:01:39Z), vendor effective date 2026-12-01, read 2026-12-04T00:33:23Z. These are the same amounts as research #532's `gpu_hour` rates (offer version `20261201195509`), so `crosscheck` passes.

Retail prices are USD, US retailers, as shown on the page. They exclude tax, shipping and rebates. Nothing was bought and no quotes were requested. Retailers that refused automated reads (Newegg, B&H, Micro Center: HTTP 403 on 2026-12-04) were skipped and not worked around.

## Review notes on the upstream work

- **research #532** has one retail observation for 14 of 16 accelerators and covers both AWS profiles. A100 80GB and RTX 4090 are missing, and it has no MSRPs. Every retail row is `price_type: list`, which v1 allows, but that label can't tell a shelf price from an MSRP: the only distinction is the conditions text. The RTX 5090 row is an out-of-stock list price (all 13 boards were unavailable), and the RTX 5080 row conflicts between markup and visible stock text. The p4de `gpu_hour` is derived (÷8), which the conditions say. The instance-hour price is recorded only in prose.
- **hardware PR #2** has GPU price facts for 5 board records (`nvidia-rtx-5090-fe` launch MSRP, RTX PRO 6000 Workstation and Max-Q CDW offers, with the RTX 3090 and Server Edition unpriced). Its ids are board ids, not the research catalog ids, and only the two crosswalked above match a research target. Its README expects retail prices to move to Pricebook proposals (#48). That move is not done here, to keep this change additive.

## Contract gaps (vNext input for research #40, not a change to v1)

1. **No `instance_hour` meter.** Multi-GPU instances can only be expressed as a derived `gpu_hour`, which is not a purchasable unit. Proposal: add `instance_hour` with an optional `accelerator_count` on the rate. Migration: additive. Existing `gpu_hour` rates stay valid.
2. **`price_type` can't separate observed retail from MSRP.** Proposal: an optional `price_basis` (`observed_offer` | `launch_msrp` | `published_rate` | `derived`). Migration: additive. Readers that ignore it keep today's behavior.
3. **No way to record "checked, no price".** v1 rates need `unit_price`. Proposal: a separate availability observation, outside `rates`, so a missing price never enters arithmetic. Migration: additive, new optional array.
4. **No retailer, availability or vendor effective-date fields.** These are in `conditions` free text today. Proposal: optional `seller`, `availability`, `vendor_effective_at`. Migration: additive.

Until #40 decides, `export` keeps all of this in `conditions` and `provenance.notes`.
