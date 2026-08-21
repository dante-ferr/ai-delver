"""Clearance-aware procedural platforming sketch generator."""

from ._compat import (
    PathShape,
    PlatformSeg,
    max_horizontal_gap,
    path_has_direction_change,
)
from ._phase import PhaseConstraints
from .platforming_generator import ProceduralPlatformingGenerator

__all__ = [
    "PathShape",
    "PhaseConstraints",
    "PlatformSeg",
    "ProceduralPlatformingGenerator",
    "max_horizontal_gap",
    "path_has_direction_change",
]
