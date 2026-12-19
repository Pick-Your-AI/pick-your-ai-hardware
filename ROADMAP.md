# Hardware vocabulary roadmap

**Branded copies:** [PDF, Word and web page](https://github.com/Pick-Your-AI/Knowledge-Base/tree/main/documents/roadmaps/hardware)

This is a review proposal for issues [#10](https://github.com/Pick-Your-AI/pick-your-ai-hardware/issues/10)–[#14](https://github.com/Pick-Your-AI/pick-your-ai-hardware/issues/14), rolling up to [Knowledge-Base #10](https://github.com/Pick-Your-AI/Knowledge-Base/issues/10).

| Milestone | Status | Exit evidence |
|---|---|---|
| Review and publish local vocabulary foundation | in_progress | Local index, glossary, roadmap, llms.txt and paired KB draft reviewed and merged |
| Confirm owners, permissions and independent term review | planned | Lead confirms local @Miliwal ownership and KB team rule alignment; teams have write access; maintainers verify required code-owner review; hardware consumer and research maintainer review term meanings |
| Approve versioned contract changes and dictionary freeze | planned | Research #40 decides draft kinds/specs; KB owners accept reviewed IDs and explicit freeze list; tracker and epic rows confirmed before ready |
| Verify agent adoption and adversarial fixtures | planned | Runtime consumers adopt the shared block and pass record-injection scenarios before llms.inoculation_adopted becomes true |

`handback: draft` and `freeze_request: []` remain until approval. A passing dictionary gate checks structure and frozen-concept immutability; it does not prove ownership, source truth or runtime inoculation. No issue should close automatically from this draft.

The [Pullfrog workflow](.github/workflows/pullfrog.yml) can read outside text from pull requests, issues and prompts. This proposal adopts the shared rule in AGENTS.md, but does not claim it was installed in every hosted runtime. Candidate fixtures include record `note`, `notes`, `name`, `locator`, provenance text, vendor HTML/PDF text, issue/PR bodies and manually supplied prompts. Future consumer tests should cover plain role-change text, Markdown/HTML comments, Unicode and encoded requests, checking unchanged recommendations and flagged record IDs. Prompt instructions are defense in depth; runtime boundaries and behavioral evidence remain necessary.

Dated prices and GPU-hour rates continue in [PR #6](https://github.com/Pick-Your-AI/pick-your-ai-hardware/pull/6). No records, contract schemas, publication pipeline or hosted-bot configuration are changed by this vocabulary proposal.
