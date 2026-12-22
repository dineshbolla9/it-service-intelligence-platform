# Temporary security exceptions

Each exception here is a known, unfixed vulnerability that CI is told to ignore. None of them is a claim that the dependency is fixed. `scripts/check_security_exceptions.py` runs in CI next to the audit: it fails when a patched release appears on PyPI, and it fails if CI ignores any ID that is not listed here.

## CVE-2026-137940 (GHSA-rr9w-vmjp-9cg9): Pillow `ImageMath` divide/modulo crash

- **Status:** open and unfixed upstream. Checked on 2026-12-22.
- **Advisory:** [GHSA-rr9w-vmjp-9cg9](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9), published 2026-12-21. Affected: Pillow `<= 13.0.0`. Patched version named by the advisory: `13.1.0`.
- **Why it cannot be fixed by upgrading today:** Pillow 13.1.0 has not been released. PyPI lists `13.0.0` as the newest release and the `13.1.0` JSON endpoint returns 404 (both checked on 2026-12-22). Older releases are affected too, so downgrading does not help.
- **What it is:** `ImageMath`'s integer divide and modulo guard against a zero divisor but not `INT32_MIN / -1`. A crafted mode-`I` image run through `ImageMath` division or modulo by `-1` crashes the process. The effect is a denial of service, with no data disclosure or code execution. GitHub rates it low.
- **Why Pillow is installed:** only as a dependency of `streamlit` (`pillow<14,>=9.2.0`); in a clean install of `requirements.txt`, `pip show pillow` lists `Required-by: streamlit`.
- **Exposure:** the vulnerable code runs only if something calls `ImageMath` division or modulo on an attacker-supplied image. The pipeline ingests an incident event log (CSV) and the dashboard shows charts built from query results. The repository imports no `PIL`, and across every `.py` file in a clean install of `requirements.txt` only Pillow's own `ImageMath.py` mentions `ImageMath`. Four other installed files import `PIL` (Streamlit's image display), none uses `ImageMath`. The pipeline takes a CSV event log and has no upload endpoint or image input. Exposure looks very low, but that is a reading of the code, not a proof.
- **What the audit shows:** `pip-audit` on the CI requirement files reports exactly one finding, this one, so the exception hides nothing else.
- **Mitigation:** the exception covers only this one ID (`--ignore-vuln CVE-2026-137940`). Every other vulnerability still fails the build. Do not add `ImageMath` operations on untrusted images.
- **Removal condition:** as soon as Pillow `>= 13.1.0` is on PyPI, `scripts/check_security_exceptions.py` fails CI. Then run `pip install -U pillow`, run the full test suite, remove the `--ignore-vuln` flag from `.github/workflows/ci.yml` and the `Makefile`, and delete this entry and the matching entry in the script.

This exception is narrow and temporary. It does not mean the project is free of known dependency vulnerabilities.
