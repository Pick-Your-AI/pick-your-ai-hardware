# Contributing

Every pull request into `main` needs approvals from two different reviewers other than the author.

Follow the [organization contribution rules](https://github.com/Pick-Your-AI/.github/blob/main/CONTRIBUTING.md) for branch naming, required checks, independent review and merging. See [AGENTS.md](AGENTS.md) for repository-specific guidance.

Search the repository (`README.md`, [INDEX.md](INDEX.md), [GLOSSARY.md](GLOSSARY.md), [ROADMAP.md](ROADMAP.md), and [llms.txt](llms.txt)) before proposing changes. Preserve `catalog/proposed/` vs. accepted-record boundaries: do not invent specs, prices, or compatibility claims without primary sources. Do not commit secrets, private data, or unverified commercial claims.

## Local checks

Run the repository validation checks with Python 3.12 before opening a pull request:

```sh
python scripts/validate_proposed.py
python -m unittest discover -s tests -p 'test_*.py' -v
python scripts/check_builds.py
python -m unittest discover -s pc-compatibility -v
```
