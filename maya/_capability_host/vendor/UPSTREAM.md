# Optional Host dependency snapshot

Soso2e/Sona-Agent-Core, commit ad54931d5117710740caa7d41c43ac458d3dc010 (PR #4 merged).
`src/`, `pyproject.toml`, README, CAPABILITY_ADAPTER are unchanged upstream files.
This is the existing Core runtime, not a second registry/policy implementation.

Private upstream cannot be fetched with Python_Tools Actions repository token.
CI installs this fixed source snapshot; standalone AssetChecker/LOD never import it.
Host install: `pip install './maya/_capability_host/vendor[capability]'`.
Update only to a reviewed upstream commit and replace the entire snapshot.
Maya Python 3.11+ host still requires compatible pydantic/jsonschema wheels.
