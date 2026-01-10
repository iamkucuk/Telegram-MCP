---
description: Publish client package to PyPI
---

# Publish to PyPI

This workflow publishes a new version of the client to PyPI.

## Prerequisites
- PyPI API token configured in `~/.pypirc`
- `build` and `twine` packages installed

## Steps

1. Bump version in `client/pyproject.toml`:
   - Patch: 0.2.1 → 0.2.2 (bug fixes, docs)
   - Minor: 0.2.1 → 0.3.0 (new features)
   - Major: 0.2.1 → 1.0.0 (breaking changes)

2. Update `client/README.md` if needed

3. Build the package:
```bash
cd /Users/furkan/Documents/projects/telegram_for_any_agent_mcp/client
rm -rf dist/
python -m build
```

4. Check the package:
```bash
twine check dist/*
```

5. Upload to PyPI:
```bash
twine upload dist/*
```

6. Verify on PyPI:
   - https://pypi.org/project/telegram-mcp/

7. Commit and push:
```bash
cd /Users/furkan/Documents/projects/telegram_for_any_agent_mcp
git add -A
git commit -m "chore: release client vX.Y.Z"
git push
```

8. Tag the release:
```bash
git tag -a vX.Y.Z -m "Release vX.Y.Z"
git push origin vX.Y.Z
```
