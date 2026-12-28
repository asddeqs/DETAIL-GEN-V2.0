# Independent review commands

Resource references: REPO = fixed E3 checkout; EVIDENCE = independent review directory; MAIN_PYTHON = isolated MAIN interpreter (3.14.7); READ_PYTHON = local Python 3.12; ORIGINAL_ENGINE = read-only R06 original MAIN-GEN.

```powershell
& MAIN_PYTHON -I -B EVIDENCE/independent_probes.py REPO EVIDENCE normal
& MAIN_PYTHON -I -B -O EVIDENCE/independent_probes.py REPO EVIDENCE optimized
& READ_PYTHON -I -B EVIDENCE/verify_sources.py REPO EVIDENCE ORIGINAL_ENGINE
git -C REPO status --porcelain
git -C REPO rev-parse HEAD
git -C REPO diff --name-only -z 429a13ac862dcb8cae73104fb417b02290ad95d7 ce0596c2f0b8c3b38b48e2d145a7d412afe8825e
git -C REPO show E1:path
git -C REPO show E3:path
```

The verification script preserves exact Git arguments and per-file SHA. Source inspection used line-numbered Get-Content for the four modules, TaskIdentity, E2 findings, E3 documents and boundary tests.

Independent GitHub connector reads:

- github.fetch: https://api.github.com/repos/asddeqs/DETAIL-GEN-V2.0/branches?per_page=100
- github.fetch: https://api.github.com/repos/asddeqs/DETAIL-GEN-V2.0/git/commits/ce0596c2f0b8c3b38b48e2d145a7d412afe8825e

A prior git ls-remote attempt could not resolve github.com within the sandbox. Connector API reads succeeded afterward. No remote mutation or TLS bypass occurred.
