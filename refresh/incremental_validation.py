"""Execute the approved live incremental candidate on guarded isolated databases.

This is validation evidence, not a deployment command.  It deliberately fails
once after both database updates are reconciled, resumes integration from the
durable ready state, and replays the same candidate to prove idempotence.
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import time

import pipeline as p
import workflow

ROOT = p.ROOT
CANDIDATE = ROOT / "refresh/outputs/20261130T213437Z-0256b1ab/manifest.json"
BASELINE = ROOT / "refresh/outputs/full_volume/isolated/baseline_manifest.json"
OUT = ROOT / "refresh/outputs/incremental_strategy"
STATE = OUT / "database_state"
INTEGRATION = OUT / "integration"


def run():
    started = time.monotonic()
    evidence = {
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "candidate": CANDIDATE.relative_to(ROOT).as_posix(),
        "candidate_sha256": p.digest(CANDIDATE),
        "baseline": BASELINE.relative_to(ROOT).as_posix(),
        "baseline_sha256": p.digest(BASELINE),
        "isolated_only": True,
    }

    def interrupt(phase):
        if phase == "before_integration":
            raise RuntimeError("intentional recovery validation")

    try:
        workflow.run_cycle(
            candidate=CANDIDATE,
            candidate_sha=evidence["candidate_sha256"],
            baseline=BASELINE,
            baseline_sha=evidence["baseline_sha256"],
            root=ROOT,
            state_dir=STATE,
            output=INTEGRATION,
            failpoint=interrupt,
        )
        raise AssertionError("intentional interruption was not reached")
    except RuntimeError as error:
        if str(error) != "intentional recovery validation":
            raise
        state = json.loads((STATE / "state.json").read_text(encoding="utf-8"))
        p.require(state["status"] == "ready", "Databases not durable-ready after interruption")
        evidence["interruption"] = {
            "phase": "before_integration",
            "database_state": state["status"],
            "powerbi_refresh_authorized": state["powerbi_refresh_authorized"],
        }

    recovered = workflow.run_cycle(
        candidate=CANDIDATE,
        candidate_sha=evidence["candidate_sha256"],
        baseline=BASELINE,
        baseline_sha=evidence["baseline_sha256"],
        root=ROOT,
        state_dir=STATE,
        output=INTEGRATION,
    )
    pointer_before = (INTEGRATION / "latest.json").read_bytes()
    replay = workflow.run_cycle(
        candidate=CANDIDATE,
        candidate_sha=evidence["candidate_sha256"],
        baseline=BASELINE,
        baseline_sha=evidence["baseline_sha256"],
        root=ROOT,
        state_dir=STATE,
        output=INTEGRATION,
    )
    pointer_after = (INTEGRATION / "latest.json").read_bytes()
    p.require(pointer_before == pointer_after, "Replay changed integration publication pointer")
    p.require(recovered["integration_bundle"] == replay["integration_bundle"], "Replay changed bundle")

    final_state = json.loads((STATE / "state.json").read_text(encoding="utf-8"))
    evidence.update(
        status="success",
        completed_utc=datetime.now(timezone.utc).isoformat(),
        elapsed_seconds=round(time.monotonic() - started, 3),
        integration_bundle=recovered["integration_bundle"],
        integration_pointer_sha256=p.digest(INTEGRATION / "latest.json"),
        final_database_state=final_state["status"],
        powerbi_refresh_authorized=final_state["powerbi_refresh_authorized"],
        replay_same_bundle=True,
        replay_same_pointer=True,
    )
    p.atomic(OUT / "isolated_incremental_validation.json", evidence)
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    run()
