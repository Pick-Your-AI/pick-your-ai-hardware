# Contributing

Follow the [organization contribution rules](https://github.com/Pick-Your-AI/.github/blob/main/CONTRIBUTING.md) and [AGENTS.md](AGENTS.md). Changes use branches and pull requests (`contrib/<handle>/<topic>` or a short topic branch). An independent approval of the latest push is required before merge. Never bypass reviews or branch protections.

Search the repository (`README.md`, [INDEX.md](INDEX.md), [GLOSSARY.md](GLOSSARY.md), [ROADMAP.md](ROADMAP.md), and [llms.txt](llms.txt)) before proposing changes. Preserve `catalog/proposed/` vs. accepted-record boundaries: do not invent specs, prices, or compatibility claims without primary sources. Do not commit secrets, private data, or unverified commercial claims.

## Local checks

Run the repository validation checks with Python 3.12 before opening a pull request:

```sh
python scripts/validate_proposed.py
python -m unittest discover -s tests -p test_validate_proposed.py -v
python scripts/check_builds.py
python -m unittest discover -s pc-compatibility -v
```
