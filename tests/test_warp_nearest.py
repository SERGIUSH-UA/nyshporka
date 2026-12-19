"""`fast_geom.warp_nearest` без тимчасових масивів — до біта як попередня версія.

Попередня версія (звірена з skimage `warp(order=0)` на 164/164 поворотах) лежить тут
еталоном. Нова переставляє лише пам'ять: ті самі float-операції в тому самому порядку,
пласка вибірка замість булевої. Замір 19.12.2026: 0.445 → 0.250 с на сторінку,
1664 виклики восьми сторінок ДАЖО 178-51-135 — побітово однакові.
"""
from __future__ import annotations

import importlib
import sys
import types
from typing import Any

import numpy as np
import pytest


def _warp_nearest() -> Any:
    """`warp_nearest` — чистий numpy, але `fast_geom` тягне shapely на рівні модуля, а в
    середовищі пакета його немає. Без shapely модуль вантажиться із заглушкою, яку тут же
    знімаємо разом із самим модулем: решта тестів бачить `sys.modules` як до нас."""
    try:
        import shapely  # noqa: F401
    except ModuleNotFoundError:
        pass
    else:
        from nyshporka.htr.patches.fast_geom import warp_nearest
        return warp_nearest
    names = ("shapely", "shapely.geometry", "shapely.ops", "nyshporka.htr.patches.fast_geom")
    saved = {n: sys.modules.get(n) for n in names}
    stub = types.ModuleType("shapely")
    stub.geometry = types.ModuleType("shapely.geometry")  # type: ignore[attr-defined]
    ops = types.ModuleType("shapely.ops")
    ops.nearest_points = ops.unary_union = None  # type: ignore[attr-defined]
    sys.modules.update({"shapely": stub, "shapely.geometry": stub.geometry,  # type: ignore[attr-defined]
                        "shapely.ops": ops})
    sys.modules.pop("nyshporka.htr.patches.fast_geom", None)
    try:
        fn = importlib.import_module("nyshporka.htr.patches.fast_geom").warp_nearest
    finally:
        for n, m in saved.items():
            if m is None:
                sys.modules.pop(n, None)
            else:
                sys.modules[n] = m
        pkg = sys.modules.get("nyshporka.htr.patches")
        if pkg is not None and saved["nyshporka.htr.patches.fast_geom"] is None:
            pkg.__dict__.pop("fast_geom", None)
    return fn


warp_nearest = _warp_nearest()


def _etalon(image, matrix, output_shape, cval):
    rows, cols = image.shape[:2]
    orr, occ = int(output_shape[0]), int(output_shape[1])
    cc = np.arange(occ, dtype=np.float64)
    rr = np.arange(orr, dtype=np.float64)[:, None]
    x = matrix[0, 0] * cc + matrix[0, 1] * rr + matrix[0, 2]
    y = matrix[1, 0] * cc + matrix[1, 1] * rr + matrix[1, 2]
    xi = np.floor(x + 0.5).astype(np.intp)
    yi = np.floor(y + 0.5).astype(np.intp)
    valid = (xi >= 0) & (xi <= cols - 1) & (yi >= 0) & (yi <= rows - 1)
    np.clip(xi, 0, cols - 1, out=xi)
    np.clip(yi, 0, rows - 1, out=yi)
    out = np.full((orr, occ), cval, dtype=image.dtype)
    out[valid] = image[yi[valid], xi[valid]]
    return out


def _affine(angle: float, sx: float, tx: float, ty: float) -> np.ndarray:
    c, s = np.cos(angle), np.sin(angle)
    return np.array([[sx * c, -s, tx], [sx * s, c, ty], [0.0, 0.0, 1.0]])


def _same(a: np.ndarray, b: np.ndarray) -> bool:
    return a.dtype == b.dtype and a.shape == b.shape and np.array_equal(a, b, equal_nan=True)


@pytest.mark.parametrize("seed", range(40))
def test_vypadkovi_povoroty_do_bita(seed: int) -> None:
    rng = np.random.default_rng(seed)
    h, w = rng.integers(1, 60, size=2)
    img = rng.random((h, w)) * 100
    img[rng.random((h, w)) < 0.05] = np.nan               # латки шва бувають з NaN
    m = _affine(rng.uniform(-0.6, 0.6), rng.uniform(0.5, 1.0),
                rng.uniform(-20, 20), rng.uniform(-20, 20))
    shape = (int(rng.integers(0, 80)), int(rng.integers(0, 80)))
    assert _same(warp_nearest(img, m, shape, 99999), _etalon(img, m, shape, 99999))


def test_pivpikseli_i_kraj() -> None:
    """Півпіксель — угору (floor(x+0.5)); −0.4 і (n−1)+0.3 — крайовий піксель, не cval."""
    img = np.arange(12, dtype=np.float64).reshape(3, 4)
    for tx in (-0.5, -0.4, -0.6, 0.5, 2.5, 3.3, 3.5):
        for ty in (-0.5, -0.4, 1.5, 2.3, 2.5):
            m = np.array([[1.0, 0.0, tx], [0.0, 1.0, ty], [0.0, 0.0, 1.0]])
            assert _same(warp_nearest(img, m, (4, 5), -1.0), _etalon(img, m, (4, 5), -1.0))


def test_tsilochyslovyi_obraz_i_cval() -> None:
    img = np.arange(20, dtype=np.uint8).reshape(4, 5)
    m = _affine(0.3, 1.0, -1.0, 1.0)
    assert _same(warp_nearest(img, m, (6, 7), 0), _etalon(img, m, (6, 7), 0))


def test_porozhnii_obraz() -> None:
    """Порожня латка: усе cval, як в еталоні (вибірка з порожнього масиву впала б)."""
    img = np.zeros((0, 5))
    m = _affine(0.1, 1.0, 0.0, 0.0)
    assert _same(warp_nearest(img, m, (3, 4), 7.0), _etalon(img, m, (3, 4), 7.0))
