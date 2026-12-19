# Hardware vocabulary index

The local data and schema extensions remain proposals. The shared contract lives in [research contracts/v1](https://github.com/Pick-Your-AI/pick-your-ai-research/tree/main/contracts/v1); database design lives in [pick-your-ai-schema](https://github.com/Pick-Your-AI/pick-your-ai-schema).

| Path | Defines |
|---|---|
| [README.md](README.md) | Repository scope, lead and shared-contract boundary |
| [catalog/proposed/README.md](catalog/proposed/README.md) | Draft kinds, fact envelope, prices and build outcome conventions |
| [scripts/validate_proposed.py](scripts/validate_proposed.py) | Local proposed-kind, basis, provenance and reference validation |
| [scripts/check_builds.py](scripts/check_builds.py) | Build memory accounting, compatibility outcomes and price derivations |
| [catalog/proposed/](catalog/proposed/) | Source-cited provisional component, system, offer and reference-build records |
| [pc-compatibility/README.md](pc-compatibility/README.md) | Typed compatibility proposal, rule meanings and source-backed versus illustrative vocabulary |
| [pc-compatibility/vocab.json](pc-compatibility/vocab.json) | Typed socket, memory and form-factor IDs and aliases |
| [pc-compatibility/compat-fields.vnext.schema.json](pc-compatibility/compat-fields.vnext.schema.json) | Proposed typed compatibility blocks |
| [pc-compatibility/pc_compat.py](pc-compatibility/pc_compat.py) | Typed compatibility normalizer and checker |
| [pc-compatibility/accelerator-crosswalk.json](pc-compatibility/accelerator-crosswalk.json) | Board-to-accelerator identity proposals |
| [accelerator-specs/PROPOSAL.md](accelerator-specs/PROPOSAL.md) | Proposed spec field definitions, memory, rate and power qualifiers |
| [accelerator-specs/schema/accelerator-spec-record.schema.json](accelerator-specs/schema/accelerator-spec-record.schema.json) | Accelerator spec evidence-record schema |
| [accelerator-specs/records/](accelerator-specs/records/) | Pinned accelerator spec evidence records |
| [accelerator-specs/sources.json](accelerator-specs/sources.json) | Source URL, retrieval date and hash manifest |
| [accelerator-specs/tools/validate.py](accelerator-specs/tools/validate.py) | Spec shape, evidence and cross-field invariants |
| [catalog/accelerator-vendors/README.md](catalog/accelerator-vendors/README.md) | Device identity, unified-pool ownership and projection eligibility |
| [catalog/accelerator-vendors/records/](catalog/accelerator-vendors/records/) | Proposed dedicated, unified and on-chip-only devices |
| [catalog/accelerator-vendors/crosswalk.json](catalog/accelerator-vendors/crosswalk.json) | Cross-repository same-device and contains-device relationships |
| [scripts/validate_accelerator_vendors.py](scripts/validate_accelerator_vendors.py) | Vendor-record, ownership, crosswalk and v1 projection checks |

See [GLOSSARY.md](GLOSSARY.md), [ROADMAP.md](ROADMAP.md), [agent entry point](llms.txt) and the [draft hand-back](https://github.com/Pick-Your-AI/Knowledge-Base/blob/contrib/zwright8/hardware-vocabulary/vocab/pick-your-ai-hardware.yaml).
