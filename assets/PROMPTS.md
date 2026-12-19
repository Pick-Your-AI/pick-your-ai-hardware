# Image Provenance — `Pick-Your-AI/pick-your-ai-hardware`

Recorded per [`pick-your-ai-brand-kit/imagery.md`](https://github.com/Pick-Your-AI/pick-your-ai-brand-kit/blob/main/imagery.md) and `github-showcase-skill` Option A icon workflow.

## `assets/icon.png`

- **Used in:** `docs/images/banner.png`, `docs/images/card.svg`, `assets/social-preview.png` (and repository showcase surfaces)
- **Date (UTC):** `2026-12-18T02:06:53Z`
- **Tool:** `codex exec` (`codex-cli 0.178.0`)
- **Model:** `gpt-6.2-astra` (as reported in Codex session rollout)
- **Seed:** `not supported`
- **Requested:** 1 image per invocation × 4 serial candidate slots (round 1)
- **Selected candidate:** `r1-slot-2` — session `01a286e0-cea4-73a3-9588-c6dc600edbf4`, source `$CODEX_HOME/generated_images/01a286e0-cea4-73a3-9588-c6dc600edbf4/exec-23bc3404-d324-4e53-913d-f4810539f8dc.png`
- **Selection rationale:** Stronger, higher-contrast stroke weight than slot 1 while staying 12/12 strict QA PASS with zero warnings, clear dual fans, bracket, edge contacts, and crisp spark at the top-right corner (slot 3 had coverage warning; slot 4 also passed).
- **Post-processing:** `showcase.py 1.0.0` (`ct-std-v1`) `content icon normalize --ground auto --strict --min-contrast 4.5 --ocr` (flat `#F0FDFA` background removed to transparent 1024 × 1024 RGBA, normalized inks `#0F766E` / `#B45309`, strict contrast and OCR verified)
- **Output SHA-256:** `53cfc576f201e0e806290cd4473a0440fb18f0764c0b23b72d48df70b2733e9a`
- **Output size:** `186511 B` (182.1 KB)
- **Alt text:** Illustration: flat geometric teal expansion card with two three-blade fans, mounting bracket, edge contacts, and a single amber spark dot at the top-right corner.
- **Raw candidates storage:** Local operator scratch workspace outside git (never committed)

### Candidate Evaluation (Round 1)

| Slot | Codex session ID | Source (`$CODEX_HOME`-relative) | Outcome |
| --- | --- | --- | --- |
| r1-slot-1 | `01a286e0-46ac-7441-8f67-3a6c9642ba4f` | `$CODEX_HOME/generated_images/01a286e0-46ac-7441-8f67-3a6c9642ba4f/exec-16844928-e865-4634-8f37-a41ade37a2e3.png` | Not selected (`qa=pass`, superseded by slot 2) |
| r1-slot-2 | `01a286e0-cea4-73a3-9588-c6dc600edbf4` | `$CODEX_HOME/generated_images/01a286e0-cea4-73a3-9588-c6dc600edbf4/exec-23bc3404-d324-4e53-913d-f4810539f8dc.png` | **Selected** (`qa=pass`, `186511 B` normalized) |
| r1-slot-3 | `01a286e1-3ec5-7900-9f4a-d2ffe0fa9d4c` | `$CODEX_HOME/generated_images/01a286e1-3ec5-7900-9f4a-d2ffe0fa9d4c/exec-7edb5b5a-dcaa-44e1-81d2-7c6d469e382c.png` | Not selected (`qa=warn`, superseded by slot 2) |
| r1-slot-4 | `01a286e1-bf52-7d73-96d1-775cbc479271` | `$CODEX_HOME/generated_images/01a286e1-bf52-7d73-96d1-775cbc479271/exec-66e8df9e-1e15-473f-bf77-16fb339de750.png` | Not selected (`qa=pass`, superseded by slot 2) |

### Verbatim Prompt

```text
NEON NIGHT REPO ICON · Pick-Your-AI/pick-your-ai-hardware

Create one square 1024 × 1024 px image of a single repository glyph.
Use a simple geometric silhouette with a luminous outline and one accent spark.
Fill the entire background with one perfectly flat #F0FDFA colour: no vignette, texture, gradient, shadow or glow in the background. Keep the glyph inside the central 688 × 688 px square.
Size class WIDE: the glyph spans close to the full 688 px width and is about 430 to 560 px tall.

GLYPH: Expansion card with two fans and an edge connector. A wide blank rounded-rectangle expansion card seen from the front, holding two equal circular fan outlines with three simple curved blades each. Along the bottom edge runs a short row of plain rectangular contact tabs, and a thin vertical mounting bracket stands at the left end. Every shape is a thin continuous outline with no writing or numbers. Flat geometric shapes, even stroke weight, nothing else.
SPARK PLACEMENT: One small filled round dot at the top-right corner of the card.
PALETTE: outline #0F766E, glow #14B8A6; one spark in #B45309.
The spark is the only filled shape and the only element in #B45309; keep the
glyph outline in #0F766E so the spark remains distinct at small sizes.

No text, letters, numbers, words, logos, brand marks, human figures or third-party IP.

Produce one image.
The lock pass renders assets/icon.png as a flat glyph in the family's light-surface
inks, without a tile or glow. Do not render the repository name in the image.
```
