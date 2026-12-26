"""Dynamic text diagnostics retain canonical mismatch gates."""

from copy import deepcopy
from typing import Any

from ui_clone.fast import qa_text
from ui_clone.fast.text_phase import MAX_SAMPLES, diagnose_phase


def capture(states: list[list[str]]) -> dict[str, Any]:
    samples = [[{"text": text, "slot": str(i), "initialViewport": False, "tag": "H1"}
                for i, text in enumerate(state)] for state in states]
    return {"samples": samples, "phaseSampleStartIndex": 0, "blocks": states[-1],
            "records": samples[-1], "captureReceipt": {"responseStatus": 200},
            "sweep": {"reachedEnd": True}}


def test_pda_phase_change_still_fails_and_identifies_missed_state() -> None:
    ref = capture([["Transformer les usages"]] * 4)
    impl = capture([["Réhabiliter"], ["Transformer les usages"],
                    ["Transformer les usages"], ["Transformer les usages"]])
    result = qa_text.compare_text(ref, impl)
    assert result["status"] == "fail"
    assert {v["kind"] for v in result["violations"]} == {
        "scroll-window-text-catalog-mismatch", "phase-window-text-catalog-mismatch",
    }
    diagnosis = result["phaseDiagnosis"]
    assert diagnosis["classification"] == "phase-overlap-with-unmatched-text"
    assert diagnosis["observedExtraText"] == ["Réhabiliter"]
    assert diagnosis["impl"]["runs"] == [
        {"state": 0, "startSample": 0, "endSample": 0},
        {"state": 1, "startSample": 1, "endSample": 3},
    ]
    assert diagnosis["timing"] == "not-measured"
    assert diagnosis["fullCycle"] == "unknown"


def test_wrong_copy_and_duplicates_are_retained() -> None:
    result = diagnose_phase(capture([["Title", "Title"]] * 4), capture([["Wrong"]] * 4))
    assert result["classification"] == "observed-content-difference"
    assert result["observedMissingText"] == ["Title", "Title"]
    assert result["observedExtraText"] == ["Wrong"]


def test_clock_is_a_candidate_and_never_excuses_mismatch() -> None:
    ref = capture([["12:40"], ["12:41"], ["12:42"], ["12:43"]])
    impl = capture([["12:40"]] * 4)
    result = qa_text.compare_text(ref, impl)
    assert result["status"] == "fail"
    assert result["phaseDiagnosis"]["ref"]["changingSlots"][0]["clockShaped"] is True
    assert result["phaseDiagnosis"]["diagnosticOnly"] is True


def test_windows_are_local_and_ignore_scroll_history() -> None:
    ref = capture([["Scrolling"], ["Hero"], ["Hero"], ["Hero"]])
    ref["phaseSampleStartIndex"] = 1
    result = diagnose_phase(ref, capture([["Hero"]] * 4))
    assert result["classification"] == "same-observed-state"
    assert result["ref"]["runs"][0]["startSample"] == 1


def test_invalid_and_truncated_evidence_cannot_claim_alignment() -> None:
    ref = capture([["Hero"]] * (MAX_SAMPLES + 1))
    assert diagnose_phase(ref, deepcopy(ref))["classification"] == "insufficient-evidence"
    ref["phaseSampleStartIndex"] = -1
    assert diagnose_phase(ref, deepcopy(ref))["classification"] == "insufficient-evidence"
    assert diagnose_phase({}, {})["classification"] == "insufficient-evidence"


def test_short_empty_and_malformed_windows_are_incomplete() -> None:
    for ref in (capture([["Hero"]]), capture([[], [], []]), {"samples": [None] * 3,
                                                                  "phaseSampleStartIndex": 0}):
        assert diagnose_phase(ref, deepcopy(ref))["classification"] == "insufficient-evidence"


def test_long_text_is_compared_in_full_and_only_examples_are_shortened() -> None:
    from ui_clone.fast.text_phase import MAX_TEXT

    ref = capture([["A" * MAX_TEXT + "missing"]] * 4)
    impl = capture([["A" * MAX_TEXT + "wrong"]] * 4)
    result = diagnose_phase(ref, impl)
    assert result["classification"] == "observed-content-difference"
    assert result["ref"]["truncated"] is False
    assert result["impl"]["truncated"] is False
    assert result["sharedStateCount"] == 0
    assert result["observedMissingText"] == ["A" * MAX_TEXT]
    assert result["missingCount"] == result["extraCount"] == 1
    assert result["observedMissingTextSha256"] != result["observedExtraTextSha256"]


def test_diagnostics_never_mutate_samples_or_acceptance() -> None:
    ref = capture([["A"], ["B"], ["A"], ["B"]])
    impl = capture([["A"], ["C"], ["A"], ["C"]])
    original = deepcopy((ref, impl))
    result = qa_text.compare_text(ref, impl)
    assert (ref, impl) == original
    assert result["status"] == "fail"
    assert result["phaseDiagnosis"]["classification"] == "phase-overlap-with-unmatched-text"
    assert result["phaseDiagnosis"]["observedMissingText"] == ["B"]
    assert result["phaseDiagnosis"]["observedExtraText"] == ["C"]


def test_phase_timestamps_belong_to_each_document() -> None:
    ref = capture([["one"], ["one"], ["two"]])
    impl = deepcopy(ref)
    ref["sampleTimesMs"] = [110, 320, 590]
    impl["sampleTimesMs"] = [200, 430, 600]
    result = diagnose_phase(ref, impl)
    assert result["timing"] == "document-local"
    assert result["ref"]["runs"][0]["lastSeenMs"] == 320
    assert result["impl"]["runs"][1]["firstSeenMs"] == 600
    assert result["fullCycle"] == "unknown"
    impl["sampleTimesMs"] = [200, 170, 600]
    assert diagnose_phase(ref, impl)["timing"] == "not-measured"


def test_identical_long_text_and_more_than_512_records_remain_measurable() -> None:
    ref = capture([["a" * 900] + [str(i) for i in range(600)]] * 4)
    result = diagnose_phase(ref, deepcopy(ref))
    assert result["classification"] == "same-observed-state"
    assert result["ref"]["truncated"] is False


def test_static_clock_offsets_are_candidates_without_granting_parity() -> None:
    from ui_clone.fast.text_phase import phase_next_step

    result = diagnose_phase(capture([["12:40"]] * 4), capture([["12:41"]] * 4))
    assert result["classification"] == "clock-shaped-observation"
    assert result["ref"]["clockSlots"] == [{"slot": "0", "values": ["12:40"]}]
    assert result["slotComparisons"][0]["refOnly"] == ["12:40"]
    assert result["slotComparisons"][0]["implOnly"] == ["12:41"]
    assert result["acceptanceEligible"] is False
    assert "cannot excuse" in phase_next_step(result)


def test_time_embedded_in_different_copy_is_a_content_difference() -> None:
    result = qa_text.compare_text(capture([["Opens at 12:40"]] * 4),
                                  capture([["Closes at 12:41"]] * 4))
    assert result["status"] == "fail"
    diagnosis = result["phaseDiagnosis"]
    assert diagnosis["classification"] == "observed-content-difference"
    assert diagnosis["ref"]["clockSlotCount"] == diagnosis["impl"]["clockSlotCount"] == 0
    assert diagnosis["observedMissingText"] == ["Opens at 12:40"]
    assert diagnosis["observedExtraText"] == ["Closes at 12:41"]


def test_missing_clock_is_a_content_difference() -> None:
    result = qa_text.compare_text(capture([["Hero", "12:40"]] * 4), capture([["Hero"]] * 4))
    assert result["status"] == "fail"
    diagnosis = result["phaseDiagnosis"]
    assert diagnosis["classification"] == "observed-content-difference"
    assert diagnosis["observedMissingText"] == ["12:40"]


def test_clock_offset_does_not_hide_swapped_nonclock_slots() -> None:
    result = diagnose_phase(capture([["A", "X", "12:40"]] * 4),
                            capture([["X", "A", "12:41"]] * 4))
    assert result["classification"] == "observed-content-difference"
    assert result["slotComparisons"][0]["refOnly"] == ["A"]
    assert result["slotComparisons"][0]["implOnly"] == ["X"]


def test_clock_diagnosis_requires_complete_unique_slot_identity() -> None:
    for duplicate in (False, True):
        ref = capture([["A", "X", "12:40"]] * 4)
        impl = capture([["X", "A", "12:41"]] * 4)
        for value in (ref, impl):
            for sample in value["samples"]:
                if duplicate:
                    sample[1]["slot"] = sample[0]["slot"]
                else:
                    sample[0].pop("slot")
                    sample[1].pop("slot")
        assert diagnose_phase(ref, impl)["classification"] == "observed-content-difference"


def test_independent_rotations_retain_slot_evidence_without_shared_page_states() -> None:
    result = diagnose_phase(capture([["A", "X"], ["B", "Y"], ["A", "X"]]),
                            capture([["A", "Y"], ["B", "X"], ["A", "Y"]]))
    assert result["classification"] == "independent-phase-observation"
    assert result["sharedStateCount"] == 0
    assert result["missingCount"] == result["extraCount"] == 0
    assert all(row["sharedCount"] == 2 and not row["refOnly"] and not row["implOnly"]
               for row in result["slotComparisons"])
    assert result["fullCycle"] == "unknown"
    assert result["combinationAssessment"] == "matching-slot-catalogs-with-unmatched-combinations"
    assert "verify title/body pairings" in result["nextStep"]
    assert result["acceptanceEligible"] is False


def test_shared_state_does_not_excuse_other_states_swapped_between_slots() -> None:
    result = diagnose_phase(capture([["A", "X"], ["B", "Y"], ["A", "X"]]),
                            capture([["A", "X"], ["Y", "B"], ["A", "X"]]))
    assert result["sharedStateCount"] == 1
    assert result["classification"] == "observed-content-difference"
    assert result["slotComparisons"][0]["refOnly"] == ["B"]
    assert result["slotComparisons"][0]["implOnly"] == ["Y"]


def test_global_catalog_does_not_hide_text_swapped_between_slots() -> None:
    result = diagnose_phase(capture([["A", "X"], ["B", "Y"], ["A", "X"]]),
                            capture([["X", "A"], ["Y", "B"], ["X", "A"]]))
    assert result["classification"] == "observed-content-difference"
    assert result["missingCount"] == result["extraCount"] == result["sharedStateCount"] == 0
    assert all(row["sharedCount"] == 0 and row["refOnly"] and row["implOnly"]
               for row in result["slotComparisons"])


def test_independent_phase_requires_observed_slot_identity() -> None:
    ref = capture([["A", "X"], ["B", "Y"], ["A", "X"]])
    impl = capture([["A", "Y"], ["B", "X"], ["A", "Y"]])
    for sample in impl["samples"]:
        for record in sample:
            record.pop("slot")
    assert diagnose_phase(ref, impl)["classification"] == "slot-identity-unavailable"


def test_shared_states_with_unavailable_slot_identity_do_not_claim_content_error() -> None:
    for mode in ("different-keys", "missing", "duplicate"):
        ref = capture([["Hero", "Body"], ["Sale", "Copy"], ["Hero", "Body"]])
        impl = capture([["Hero", "Body"], ["Hero", "Body"], ["Sale", "Copy"]])
        for sample in impl["samples"]:
            if mode == "different-keys":
                for record in sample:
                    record["slot"] = "other/" + record["slot"]
            elif mode == "missing":
                sample[0].pop("slot")
            else:
                sample[1]["slot"] = sample[0]["slot"]
        result = diagnose_phase(ref, impl)
        assert result["classification"] == "slot-identity-unavailable"
        assert result["slotIdentity"] == "unavailable"
        assert result["missingCount"] == result["extraCount"] == 0
        assert "corresponding slot identities" in result["nextStep"]
        assert result["acceptanceEligible"] is False


def test_unavailable_slot_identity_does_not_excuse_absent_text() -> None:
    ref = capture([["Hero", "Missing"]] * 3)
    impl = capture([["Hero"]] * 3)
    for sample in impl["samples"]:
        sample[0].pop("slot")
    result = qa_text.compare_text(ref, impl)
    assert result["status"] == "fail"
    diagnosis = result["phaseDiagnosis"]
    assert diagnosis["classification"] == "observed-content-difference"
    assert diagnosis["observedMissingText"] == ["Missing"]
    assert diagnosis["slotIdentity"] == "unavailable"


def test_followup_distinguishes_recapture_from_scroll_and_unmatched_copy() -> None:
    from ui_clone.fast.text_phase import phase_next_step

    assert "Recapture" in phase_next_step({"classification": "insufficient-evidence"})
    assert "scroll-window" in phase_next_step({"classification": "same-observed-state"})
    assert "unmatched text" in phase_next_step({"classification": "phase-overlap-with-unmatched-text"})
    assert "unmatched rendered text" in phase_next_step({"classification": "observed-content-difference"})


def test_hard_record_budget_is_explicitly_incomplete() -> None:
    from ui_clone.fast.text_phase import MAX_RECORDS

    ref = capture([[str(i) for i in range(MAX_RECORDS + 1)]] * 3)
    result = diagnose_phase(ref, deepcopy(ref))
    assert result["classification"] == "insufficient-evidence"
    assert result["ref"]["truncated"] is True
