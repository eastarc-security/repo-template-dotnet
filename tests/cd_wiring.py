#!/usr/bin/env python3
"""Assert the attestation steps in _dotnet-cd.yml are wired to fail closed.

Every published package carries two attestations on the same digest: SLSA
build provenance and a CycloneDX SBOM. Each property below can break without a
red build, because the release still publishes; it just publishes without the
evidence, or with evidence about a different file:

  order           every attestation step must run after both Pack steps and
                  before the push. After the push, a failed attestation leaves a
                  published, unattested version, and versions are immutable.
  subject         both attest the files the push publishes, ./artifacts/*.nupkg.
                  A different subject attests something that never ships.
  mode            actions/attest decides what it records from its inputs: no
                  predicate and no sbom-path means provenance, sbom-path means
                  SBOM. A stray input silently turns one into the other.
  gating          each step is skipped by its own input and no other, so turning
                  one off cannot turn the other off with it.
  sbom file       the attest step reads the file the generate step writes.
  grants          the job keeps id-token and attestations write whatever the
                  inputs are, so turning one off skips a step rather than
                  changing the job's shape.

    python3 tests/cd_wiring.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "_dotnet-cd.yml"
ATTEST = re.compile(r"^actions/attest@[0-9a-f]{40}$")
SUBJECT = "./artifacts/*.nupkg"
SBOM_FILE = "${{ runner.temp }}/sbom/sbom.cdx.json"

PACK_STEPS = ["Pack", "Pack (nuget)"]
PUBLISH_STEP = "Publish to GitHub Packages"
PROVENANCE_STEP = "Attest build provenance"
SBOM_GENERATE_STEP = "Generate SBOM"
SBOM_ATTEST_STEP = "Attest SBOM"

failures: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"  {'OK  ' if ok else 'FAIL'}  {label}{'' if ok else f' — {detail}'}")
    if not ok:
        failures.append(label)


def main() -> int:
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    # PyYAML reads the bare key `on` as the boolean True.
    inputs = doc[True]["workflow_call"]["inputs"]
    job = doc["jobs"]["publish"]
    steps = job["steps"]
    names = [s.get("name") for s in steps]
    by_name = {s.get("name"): s for s in steps}

    for name in ["attest-provenance", "attest-sbom"]:
        spec = inputs.get(name, {})
        check(f"input {name} is an optional boolean defaulting to true",
              spec.get("type") == "boolean" and spec.get("required") is False
              and spec.get("default") is True,
              str(spec))

    required = PACK_STEPS + [PUBLISH_STEP, PROVENANCE_STEP, SBOM_GENERATE_STEP, SBOM_ATTEST_STEP]
    missing = [n for n in required if n not in by_name]
    check("every step this test reasons about exists", not missing, str(missing))
    if missing:
        print(f"\n{len(failures)} check(s) failed")
        return 1

    # --- order ----------------------------------------------------------------
    last_pack = max(names.index(n) for n in PACK_STEPS)
    publish = names.index(PUBLISH_STEP)
    for name in [SBOM_GENERATE_STEP, PROVENANCE_STEP, SBOM_ATTEST_STEP]:
        i = names.index(name)
        check(f"'{name}' runs after both Pack steps and before the push",
              last_pack < i < publish, f"position {i}, last pack {last_pack}, push {publish}")
    check("the SBOM is generated before it is attested",
          names.index(SBOM_GENERATE_STEP) < names.index(SBOM_ATTEST_STEP))

    # --- the two attest steps -------------------------------------------------
    provenance = by_name[PROVENANCE_STEP]
    sbom_attest = by_name[SBOM_ATTEST_STEP]
    for label, step in [("provenance", provenance), ("SBOM", sbom_attest)]:
        uses = step.get("uses", "")
        check(f"{label}: uses actions/attest pinned to a commit", bool(ATTEST.match(uses)), uses)
        check(f"{label}: subject is the published files",
              (step.get("with") or {}).get("subject-path") == SUBJECT,
              str((step.get("with") or {}).get("subject-path")))
    check("both attest steps run the same commit of the action",
          provenance.get("uses") == sbom_attest.get("uses"),
          f"{provenance.get('uses')} vs {sbom_attest.get('uses')}")

    prov_with = set(provenance.get("with") or {})
    check("provenance: only a subject, so actions/attest records SLSA provenance",
          prov_with == {"subject-path"}, str(sorted(prov_with)))
    sbom_with = set(sbom_attest.get("with") or {})
    check("SBOM: a subject and an sbom-path, and no predicate",
          sbom_with == {"subject-path", "sbom-path"}, str(sorted(sbom_with)))

    # --- gating ---------------------------------------------------------------
    check("provenance is gated on attest-provenance alone",
          provenance.get("if") == "inputs.attest-provenance", str(provenance.get("if")))
    for name in [SBOM_GENERATE_STEP, SBOM_ATTEST_STEP]:
        cond = by_name[name].get("if")
        check(f"'{name}' is gated on attest-sbom alone", cond == "inputs.attest-sbom", str(cond))

    # --- the SBOM file --------------------------------------------------------
    generate = by_name[SBOM_GENERATE_STEP].get("run", "")
    check("SBOM: attests the file the generate step writes",
          (sbom_attest.get("with") or {}).get("sbom-path") == SBOM_FILE
          and 'out="$RUNNER_TEMP/sbom"' in generate
          and "--filename sbom.cdx.json" in generate,
          str((sbom_attest.get("with") or {}).get("sbom-path")))

    # --- grants ---------------------------------------------------------------
    perms = job.get("permissions") or {}
    check("job keeps id-token: write and attestations: write",
          perms.get("id-token") == "write" and perms.get("attestations") == "write",
          str(perms))

    print()
    if failures:
        print(f"{len(failures)} check(s) failed")
        return 1
    print("attestations are wired to fail closed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
