# Repository checks

Install uv and Python 3.12. Run `bash .github/check.sh` from the repository root. The same command runs on pull requests and pushes to main.

Ruff checks formatting and function signatures. ty checks static types. Annotation checks measure missing arguments and returns, not inferred type coverage. Pytest requires 100% line and branch coverage across `src`. The final step builds a wheel or a source archive without publishing.
