# Contributing to `aspen-auto`

Thank you for contributing!

## Clean-Room & IP Policy (Strict)
- **Never commit proprietary Aspen Technology files**: No `.dll`, `.tlb`, `.bkp`, `.apw`, `.rep` copied from licensed examples, extracted Help databases, or decrypted databank parameter tables.
- All algorithms, thermodynamic heuristics, and column correlations must be based on published chemical engineering literature or public COM Automation interfaces (`Apwn.Document`).

## Development Workflow
```bash
pip install -e ".[dev]"
pytest -m "not live_com" -v
```
Tests without `-m live_com` MUST pass on Linux, macOS, and Windows with no Aspen Plus installed (using `tests/fakes.py` `FakeApwnDocument`).
