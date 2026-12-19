"""Synthetic temporal activity remains distinct from pixel fidelity."""

import json

import numpy as np
import pytest

from ui_clone.fast.hero_activity import compare_activity


def particles(seed: int, right: bool = False) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    images = []
    for _ in range(2):
        image = np.zeros((256, 256, 3), dtype=np.uint8)
        for _ in range(400):
            y = int(rng.integers(5, 250))
            x = int(rng.integers(133 if right else 5, 250 if right else 122))
            image[y:y + 2, x:x + 2] = rng.integers(100, 256)
        images.append(image)
    return images[0], images[1]


def blank() -> tuple[np.ndarray, np.ndarray]:
    image = np.zeros((256, 256, 3), dtype=np.uint8)
    return image, image.copy()


def test_independent_particle_seeds_have_shared_spatial_activity() -> None:
    frames = {"r1": particles(10), "r2": particles(20), "c1": particles(30)}
    original = frames["c1"][0].copy()
    result = compare_activity(frames)
    assert result["verdict"] == "activity_observed"
    assert result["referenceActivityConsistent"]
    assert result["diagnosticOnly"] and not result["acceptanceEligible"]
    assert result["calibration"] == "uncalibrated"
    assert result["comparisons"]["r1_c1"]["occupancyOverlap"] > 0.7
    assert result["comparisons"]["r1_c1"]["energyOverlap"] > 0.7
    assert not np.array_equal(frames["r1"][0], frames["c1"][0])
    np.testing.assert_array_equal(frames["c1"][0], original)
    json.dumps(result, allow_nan=False)


def test_blank_candidate_is_stationary_despite_independent_references() -> None:
    result = compare_activity({"r1": particles(10), "r2": particles(20), "c1": blank()})
    assert result["verdict"] == "candidate_stationary_in_reference_region"
    assert result["visits"]["c1"]["ae"] == 0
    assert result["comparisons"]["r1_c1"]["activeBlockJaccard"] == 0


def test_stationary_particle_image_also_has_no_temporal_activity() -> None:
    image = particles(30)[0]
    result = compare_activity({"r1": particles(10), "r2": particles(20), "c1": (image, image.copy())})
    assert result["verdict"] == "candidate_stationary_in_reference_region"


def test_wrong_region_activity_is_not_confused_with_stationary_candidate() -> None:
    result = compare_activity({"r1": particles(10), "r2": particles(20), "c1": particles(30, right=True)})
    assert result["verdict"] == "candidate_activity_in_different_region"
    assert result["visits"]["c1"]["ae"] > 0
    assert result["comparisons"]["r1_c1"]["occupancyOverlap"] == 0


@pytest.mark.parametrize("candidate_active", [False, True])
def test_static_references_do_not_imply_clone_motion_fidelity(candidate_active: bool) -> None:
    result = compare_activity({"r1": blank(), "r2": blank(), "c1": particles(30) if candidate_active else blank()})
    assert result["verdict"] == "no_reference_activity"
    assert not result["referenceActivityConsistent"]
    assert result["comparisons"]["r1_r2"]["activeBlockJaccard"] is None
    assert not result["acceptanceEligible"]


@pytest.mark.parametrize("repeat", [blank(), particles(20, right=True)])
def test_divergent_references_suppress_stationary_clone_conclusion(repeat: tuple[np.ndarray, np.ndarray]) -> None:
    result = compare_activity({"r1": particles(10), "r2": repeat, "c1": blank()})
    assert result["verdict"] == "uncertain_reference_activity"
    assert not result["referenceActivityConsistent"]


def test_raw_single_channel_change_is_reported_without_threshold_erasure() -> None:
    first, second = blank()
    second[3, 5, 1] = 1
    result = compare_activity({arm: (first, second) for arm in ("r1", "r2", "c1")})
    for visit in result["visits"].values():
        assert visit["ae"] == 1 and visit["salientPixels"] == 0
        assert visit["meanChannelMaxDelta"] > 0


def test_large_reference_energy_disagreement_is_uncertain() -> None:
    first, second = particles(20)
    faint = (first // 16, second // 16)
    result = compare_activity({"r1": particles(10), "r2": faint, "c1": blank()})
    assert result["verdict"] == "uncertain_reference_activity"
    assert result["comparisons"]["r1_r2"]["energyOverlap"] < 0.2


@pytest.mark.parametrize("defect", ["arms", "dtype", "rgba", "shape", "empty", "large", "list"])
def test_invalid_input_fails_closed(defect: str) -> None:
    frames = {arm: blank() for arm in ("r1", "r2", "c1")}
    if defect == "arms":
        del frames["r2"]
    elif defect == "dtype":
        frames["c1"] = (np.zeros((256, 256, 3)), frames["c1"][1])
    elif defect == "rgba":
        frames["c1"] = (np.zeros((256, 256, 4), dtype=np.uint8), frames["c1"][1])
    elif defect == "shape":
        frames["c1"] = (np.zeros((128, 256, 3), dtype=np.uint8), frames["c1"][1])
    elif defect == "empty":
        frames["c1"] = (np.zeros((0, 256, 3), dtype=np.uint8), frames["c1"][1])
    elif defect == "large":
        frames["c1"] = (np.zeros((2001, 2000, 3), dtype=np.uint8), frames["c1"][1])
    else:
        frames["c1"] = list(frames["c1"])  # type: ignore[assignment]
    with pytest.raises(ValueError):
        compare_activity(frames)
