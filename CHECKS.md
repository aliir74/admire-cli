# Repository checks

Install uv and Python 3.12. Run `bash .github/check.sh` from the repository root. The same command runs on pull requests and pushes to main.

Python is pinned in `.python-version` and packages in `uv.lock`. Tests run offline: the HTTP transport is scripted, credentials live in a temporary folder, and any unscripted request fails.

- Ruff checks lint, formatting and annotations on every function in `src` and `tests`. It rejects `Any` as a whole parameter or return type.
- ty checks static types. Warnings fail. Neither tool measures a type coverage percentage; `dict[str, Any]` is still used for server JSON.
- Pytest requires 100% line and branch coverage across `src`, with no exclusions. Warnings fail, including leaked sockets.
- The final step builds a wheel in a temporary folder without publishing.
