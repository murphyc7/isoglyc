# ADR-0004: Licence and governance

**Status:** Proposed (licence choice to be confirmed by the maintainer)

## Context

The project is solo-maintained, open to collaboration, medical-adjacent, and may be wrapped by an app in a separate repository.

## Decision

1. **Apache-2.0.** It carries an explicit patent grant and standard no-warranty and no-liability terms, and it is permissive enough for wrapper applications. MIT was considered (simpler, no patent grant). Copyleft licences were rejected because they would deter wrapper apps.
2. **Protected `main`:** pull requests only, one approving review, code owner review, required CI and DCO checks, linear history, no force pushes. `CODEOWNERS` covers ADRs, controllers and core.
3. **Descriptive Commits** and **Semantic Versioning,** with a Keep a Changelog file.
4. **Releases** through GitHub Actions and PyPI trusted publishing, with no stored tokens.
5. **Code of conduct:** Contributor Covenant.
6. **Naming:** the project name and package never include manufacturer or product trademarks.
7. **Citation:** `CITATION.cff` is maintained, with a Zenodo DOI if the project is published.

## Consequences

- Contributors keep their copyright and grant a licence under the DCO.
- Strict merge rules slow solo changes slightly but build trust for later contributors.
- The licence should be revisited before any commercial or clinical use.
