"""Back-compat loader for procedural platforming tests.

Prefer ``python -m unittest level.procedural.tests``; this module re-exports
the same cases under the historical module path.
"""

from level.procedural.tests import (
    TestClearanceGenerator,
    TestDeltaGapLimits,
    TestFloatingPlatformPits,
    TestSpikeTraps,
    TestTravelDirectionBias,
)

__all__ = [
    "TestClearanceGenerator",
    "TestDeltaGapLimits",
    "TestFloatingPlatformPits",
    "TestSpikeTraps",
    "TestTravelDirectionBias",
]
