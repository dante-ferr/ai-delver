"""Pixel rasterizer: fill, outline, corner AA, physics-driven fold shades."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import pyglet
from pyglet.gl import (
    GL_NEAREST,
    GL_TEXTURE_2D,
    GL_TEXTURE_MAG_FILTER,
    GL_TEXTURE_MIN_FILTER,
    glBindTexture,
    glTexParameteri,
)

if TYPE_CHECKING:
    from .delver_cloak import DelverCloak


class CloakRaster:
    """Builds the integer-pixel cloak sprite from the live cloth mesh."""

    def __init__(self, cloak: "DelverCloak"):
        self._c = cloak

    def ensure_sprite(self) -> None:
        c = self._c
        if c._pixels_ready or not c._skeleton.render:
            return
        c._batch = pyglet.graphics.Batch()
        image = pyglet.image.ImageData(1, 1, "RGBA", bytes(c._fill))
        c._sprite = pyglet.sprite.Sprite(image, batch=c._batch)
        c._sprite.scale = 1.0
        c._pixels_ready = True

    def upload(self) -> None:
        c = self._c
        if c._sprite is None:
            return

        pos = c._pos
        n = c._n
        pad = max(1, c._bulk_inflate) + 1
        min_x = math.floor(min(pos[i][0] for i in range(n))) - pad
        max_x = math.ceil(max(pos[i][0] for i in range(n))) + pad
        min_y = math.floor(min(pos[i][1] for i in range(n))) - pad
        max_y = math.ceil(max(pos[i][1] for i in range(n))) + pad
        width = max(1, max_x - min_x)
        height = max(1, max_y - min_y)
        fill = [False] * (width * height)

        def stamp(ix: int, iy: int) -> None:
            if 0 <= ix < width and 0 <= iy < height:
                fill[iy * width + ix] = True

        def stamp_line(x0: float, y0: float, x1: float, y1: float) -> None:
            dx = x1 - x0
            dy = y1 - y0
            steps = max(1, int(math.ceil(max(abs(dx), abs(dy)))))
            for s in range(steps + 1):
                t = s / steps
                stamp(int(round(x0 + dx * t)) - min_x, int(round(y0 + dy * t)) - min_y)

        def stamp_span_line(x0: float, y0: float, x1: float, y1: float) -> None:
            stamp_line(x0, y0, x1, y1)
            if abs(y1 - y0) < 0.5:
                y = (y0 + y1) * 0.5
                lo, hi = (x0, x1) if x0 <= x1 else (x1, x0)
                iy = int(round(y)) - min_y
                if 0 <= iy < height:
                    ix0 = max(0, int(math.floor(lo)) - min_x)
                    ix1 = min(width - 1, int(math.ceil(hi)) - min_x)
                    row = iy * width
                    for ix in range(ix0, ix1 + 1):
                        fill[row + ix] = True

        for r in range(c._rows - 1):
            for col in range(c._cols - 1):
                p00 = pos[c._idx(col, r)]
                p10 = pos[c._idx(col + 1, r)]
                p01 = pos[c._idx(col, r + 1)]
                p11 = pos[c._idx(col + 1, r + 1)]
                edge = max(
                    abs(p01[0] - p00[0]),
                    abs(p01[1] - p00[1]),
                    abs(p11[0] - p10[0]),
                    abs(p11[1] - p10[1]),
                    abs(p10[0] - p00[0]),
                    abs(p10[1] - p00[1]),
                    1.0,
                )
                steps = max(2, int(math.ceil(edge)))
                for s in range(steps + 1):
                    t = s / steps
                    lx = p00[0] + (p01[0] - p00[0]) * t
                    ly = p00[1] + (p01[1] - p00[1]) * t
                    rx = p10[0] + (p11[0] - p10[0]) * t
                    ry = p10[1] + (p11[1] - p10[1]) * t
                    stamp_span_line(lx, ly, rx, ry)
                    tx = p00[0] + (p10[0] - p00[0]) * t
                    ty = p00[1] + (p10[1] - p00[1]) * t
                    bx = p01[0] + (p11[0] - p01[0]) * t
                    by = p01[1] + (p11[1] - p01[1]) * t
                    stamp_line(tx, ty, bx, by)
                stamp_line(p00[0], p00[1], p10[0], p10[1])
                stamp_line(p01[0], p01[1], p11[0], p11[1])
                stamp_line(p00[0], p00[1], p01[0], p01[1])
                stamp_line(p10[0], p10[1], p11[0], p11[1])

        patched = fill[:]
        for iy in range(1, height - 1):
            row = iy * width
            for ix in range(1, width - 1):
                idx = row + ix
                if patched[idx]:
                    continue
                neigh = (
                    int(fill[idx - 1])
                    + int(fill[idx + 1])
                    + int(fill[idx - width])
                    + int(fill[idx + width])
                )
                if neigh >= 3:
                    patched[idx] = True
        fill = patched

        # Morphological dilate for bulk — sides + hem only. Never grow upward
        # into the ∩ collar cutout (that reads as shoulder coverage).
        for _ in range(max(0, c._bulk_inflate)):
            grown = fill[:]
            for iy in range(height):
                row = iy * width
                for ix in range(width):
                    idx = row + ix
                    if fill[idx]:
                        continue
                    if (
                        (ix > 0 and fill[idx - 1])
                        or (ix + 1 < width and fill[idx + 1])
                        or (iy > 0 and fill[idx - width])
                    ):
                        grown[idx] = True
            fill = grown

        outline = [False] * (width * height)
        for iy in range(height):
            row = iy * width
            for ix in range(width):
                idx = row + ix
                if not fill[idx]:
                    continue
                if (
                    ix == 0
                    or iy == 0
                    or ix == width - 1
                    or iy == height - 1
                    or not fill[idx - 1]
                    or not fill[idx + 1]
                    or not fill[idx - width]
                    or not fill[idx + width]
                ):
                    outline[idx] = True

        aa = [False] * (width * height)

        def shade_stamp(ix: int, iy: int) -> None:
            if 0 <= ix < width and 0 <= iy < height:
                idx = iy * width + ix
                if fill[idx] and not outline[idx]:
                    aa[idx] = True

        def shade_line(x0: float, y0: float, x1: float, y1: float) -> None:
            dx = x1 - x0
            dy = y1 - y0
            steps = max(1, int(math.ceil(max(abs(dx), abs(dy)))))
            for s in range(steps + 1):
                t = s / steps
                shade_stamp(
                    int(round(x0 + dx * t)) - min_x,
                    int(round(y0 + dy * t)) - min_y,
                )

        self._paint_physics_shades(shade_line, shade_stamp, min_x, min_y)

        for iy in range(1, height - 1):
            row = iy * width
            for ix in range(1, width - 1):
                idx = row + ix
                if not fill[idx] or outline[idx]:
                    continue
                n = outline[idx - width]
                s = outline[idx + width]
                w = outline[idx - 1]
                e = outline[idx + 1]
                nw_out = not fill[idx - width - 1]
                ne_out = not fill[idx - width + 1]
                sw_out = not fill[idx + width - 1]
                se_out = not fill[idx + width + 1]
                if (n and w and nw_out) or (n and e and ne_out) or (
                    s and w and sw_out
                ) or (s and e and se_out):
                    aa[idx] = True

        fill_b = bytes(c._fill)
        aa_b = bytes(c._aa)
        out_b = bytes(c._outline)
        empty = b"\x00\x00\x00\x00"
        raw = bytearray(width * height * 4)
        for i in range(width * height):
            o = i * 4
            if outline[i]:
                raw[o : o + 4] = out_b
            elif aa[i]:
                raw[o : o + 4] = aa_b
            elif fill[i]:
                raw[o : o + 4] = fill_b
            else:
                raw[o : o + 4] = empty

        image = pyglet.image.ImageData(width, height, "RGBA", bytes(raw))
        texture = image.get_texture()
        glBindTexture(GL_TEXTURE_2D, texture.id)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST)
        c._sprite.image = texture
        c._sprite.x = float(min_x)
        c._sprite.y = float(min_y)

    def _node_fold_scores(self) -> list[float]:
        """Per-node fold amount from live strain + curvature (0 = flat, 1+ = folded)."""
        c = self._c
        pos = c._pos
        scores = [0.0] * c._n
        rest_x = c._col_spacing
        rest_y = c._row_spacing
        gain_c = c._shade_compress_gain
        gain_k = c._shade_curvature_gain

        for r in range(c._rows):
            for col in range(c._cols - 1):
                i = c._idx(col, r)
                j = c._idx(col + 1, r)
                a, b = pos[i], pos[j]
                dist = math.hypot(b[0] - a[0], b[1] - a[1]) or 1e-6
                # Compression only — stretched cloth is a highlight, not a crease.
                compress = max(0.0, (rest_x - dist) / rest_x)
                if compress > 0.0:
                    scores[i] += compress * gain_c
                    scores[j] += compress * gain_c

            for col in range(1, c._cols - 1):
                i = c._idx(col, r)
                pl = pos[c._idx(col - 1, r)]
                pc = pos[i]
                pr = pos[c._idx(col + 1, r)]
                v1x, v1y = pl[0] - pc[0], pl[1] - pc[1]
                v2x, v2y = pr[0] - pc[0], pr[1] - pc[1]
                n1 = math.hypot(v1x, v1y) or 1e-6
                n2 = math.hypot(v2x, v2y) or 1e-6
                cos_a = (v1x * v2x + v1y * v2y) / (n1 * n2)
                # Flat row ≈ cos -1; sharper folds raise cos toward +1.
                bend = max(0.0, (cos_a + 1.0) * 0.5)
                scores[i] += bend * gain_k

                # Valley depth: how far pc sits off the chord pl–pr (recessed fold).
                chord_x, chord_y = pr[0] - pl[0], pr[1] - pl[1]
                chord_len = math.hypot(chord_x, chord_y) or 1e-6
                # Perpendicular in 2D (rotate chord).
                nx, ny = -chord_y / chord_len, chord_x / chord_len
                mid_x = (pl[0] + pr[0]) * 0.5
                mid_y = (pl[1] + pr[1]) * 0.5
                depth = abs((pc[0] - mid_x) * nx + (pc[1] - mid_y) * ny)
                scores[i] += (depth / max(rest_x, 1e-6)) * gain_k * 0.5

        for r in range(c._rows - 1):
            for col in range(c._cols):
                i = c._idx(col, r)
                j = c._idx(col, r + 1)
                a, b = pos[i], pos[j]
                dist = math.hypot(b[0] - a[0], b[1] - a[1]) or 1e-6
                compress = max(0.0, (rest_y - dist) / rest_y)
                if compress > 0.0:
                    scores[i] += compress * gain_c * 0.5
                    scores[j] += compress * gain_c * 0.5

        return scores

    def _paint_physics_shades(
        self, shade_line, shade_stamp, min_x: int, min_y: int
    ) -> None:
        """Shade only where the live mesh is actually folding / compressing."""
        c = self._c
        pos = c._pos
        scores = self._node_fold_scores()
        threshold = c._shade_threshold

        for r in range(c._rows):
            for col in range(c._cols):
                i = c._idx(col, r)
                if scores[i] < threshold:
                    continue
                pc = pos[i]
                shade_stamp(int(round(pc[0])) - min_x, int(round(pc[1])) - min_y)
                # Follow the fold down the column while score stays hot.
                if r + 1 < c._rows:
                    j = c._idx(col, r + 1)
                    if scores[j] >= threshold * 0.55 or scores[i] >= threshold * 1.2:
                        below = pos[j]
                        shade_line(pc[0], pc[1], below[0], below[1])

        # Compressed horizontal edges become crease strokes.
        rest_x = c._col_spacing
        for r in range(c._rows):
            for col in range(c._cols - 1):
                i = c._idx(col, r)
                j = c._idx(col + 1, r)
                a, b = pos[i], pos[j]
                dist = math.hypot(b[0] - a[0], b[1] - a[1]) or 1e-6
                compress = max(0.0, (rest_x - dist) / rest_x)
                if compress * c._shade_compress_gain < threshold:
                    continue
                shade_line(a[0], a[1], b[0], b[1])
                if r + 1 < c._rows:
                    a2 = pos[c._idx(col, r + 1)]
                    b2 = pos[c._idx(col + 1, r + 1)]
                    shade_line(
                        (a[0] + b[0]) * 0.5,
                        (a[1] + b[1]) * 0.5,
                        (a2[0] + b2[0]) * 0.5,
                        (a2[1] + b2[1]) * 0.5,
                    )
