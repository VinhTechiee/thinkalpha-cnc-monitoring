"""Use versioned experiment metadata with the existing v1 wire format."""

from collections.abc import Mapping
import math
from typing import Any


def v1_machining_fields(experiment: Mapping[str, Any]) -> dict[str, Any]:
    """Project the common fields of a schema-validated experiment into a v1 manifest."""
    fields = {
        "experiment_id": experiment["ExperimentId"],
        "tool_id": experiment["ToolId"],
        "spindle_speed": experiment["SpindleSpeedRpm"],
        "feed_rate": experiment["FeedRateMmMin"],
        "depth_of_cut": experiment["AxialDepthMm"],
        "width_of_cut": experiment["RadialDepthMm"],
    }
    if any(value is None for value in fields.values()):
        raise ValueError("v1 manifests require complete machining metadata")
    return fields


def tooth_passing_frequency_hz(spindle_speed_rpm: float | None, tooth_count: int | None) -> float | None:
    """Compute the nominal tooth passing frequency when both inputs are known."""
    if spindle_speed_rpm is None or tooth_count is None:
        return None
    if (type(spindle_speed_rpm) not in (int, float) or spindle_speed_rpm < 0
            or type(tooth_count) is not int or tooth_count <= 0):
        raise ValueError("TPF requires nonnegative spindle speed and a positive integer tooth count")
    try:
        frequency_hz = (spindle_speed_rpm / 60) * tooth_count
    except OverflowError as error:
        raise ValueError("TPF exceeds the supported numeric range") from error
    if not math.isfinite(frequency_hz):
        raise ValueError("TPF must be finite")
    return frequency_hz
