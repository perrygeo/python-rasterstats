import os

import numpy as np
import pytest
import rasterio
from affine import Affine
import pytest
import numpy as np

from rasterstats import point_query
from rasterstats.point import bilinear, geom_xys, point_window_unitxy
from rasterstats.io import Raster, window_bounds

raster = os.path.join(os.path.dirname(__file__), "data/slope.tif")
raster_nodata = os.path.join(os.path.dirname(__file__), "data/slope_nodata.tif")

with rasterio.open(raster) as src:
    affine = src.transform


@pytest.mark.parametrize("interpolate", ["nearest", "bilinear"])
def test_point_query_nan_nodata(interpolate):
    data = np.array([[1.0, np.nan], [3.0, 4.0]])
    points = [
        {"type": "Point", "coordinates": xy}
        for xy in [(0.75, 1.25), (1.5, 1.5), (-0.25, 1.5)]
    ]
    assert point_query(
        points,
        data,
        affine=Affine(1, 0, 0, 0, -1, 2),
        nodata=np.nan,
        interpolate=interpolate,
    ) == [1.0, None, None]


@pytest.mark.parametrize("nodata", [2**64, 10**20])
@pytest.mark.parametrize("interpolate", ["nearest", "bilinear"])
def test_point_query_large_integer_nodata(nodata, interpolate):
    data = np.array([[1.0, nodata], [3.0, 4.0]], dtype="float64")
    points = [{"type": "Point", "coordinates": xy} for xy in [(0.75, 1.25), (1.5, 1.5)]]
    assert point_query(
        points,
        data,
        affine=Affine(1, 0, 0, 0, -1, 2),
        nodata=nodata,
        interpolate=interpolate,
    ) == [1.0, None]


def test_unitxy_ul():
    win, unitxy = point_window_unitxy(245300, 1000073, affine)
    assert win == ((30, 32), (38, 40))
    x, y = unitxy
    # should be in LR of new unit square
    assert x > 0.5
    assert y < 0.5


def test_unitxy_ur():
    win, unitxy = point_window_unitxy(245318, 1000073, affine)
    assert win == ((30, 32), (39, 41))
    x, y = unitxy
    # should be in LL of new unit square
    assert x < 0.5
    assert y < 0.5

    win, unitxy = point_window_unitxy(245296, 1000073, affine)
    assert win == ((30, 32), (38, 40))
    x, y = unitxy
    # should be in LL of new unit square
    assert x < 0.5
    assert y < 0.5


def test_unitxy_lr():
    win, unitxy = point_window_unitxy(245318, 1000056, affine)
    assert win == ((31, 33), (39, 41))
    x, y = unitxy
    # should be in UL of new unit square
    assert x < 0.5
    assert y > 0.5


def test_unitxy_ll():
    win, unitxy = point_window_unitxy(245300, 1000056, affine)
    assert win == ((31, 33), (38, 40))
    x, y = unitxy
    # should be in UR of new unit square
    assert x > 0.5
    assert y > 0.5


def test_bilinear():
    import numpy as np

    arr = np.array([[1.0, 2.0], [3.0, 4.0]])

    assert bilinear(arr, 0, 0) == 3.0
    assert bilinear(arr, 1, 0) == 4.0
    assert bilinear(arr, 1, 1) == 2.0
    assert bilinear(arr, 0, 1) == 1.0
    assert bilinear(arr, 0.5, 0.5) == arr.mean()
    assert bilinear(arr, 0.95, 0.95) < 4.0
    assert bilinear(arr, 0.05, 0.95) > 1.0


def test_xy_array_bilinear_window():
    """integration test"""
    x, y = (245309, 1000064)

    with rasterio.open(raster) as src:
        win, unitxy = point_window_unitxy(x, y, affine)
        arr = src.read(1, window=win)

    val = bilinear(arr, *unitxy)
    assert round(val) == 74


def test_point_query():
    point = "POINT(245309 1000064)"
    val = point_query(point, raster)[0]
    assert round(val) == 74


def test_point_query_geojson():
    point = "POINT(245309 1000064)"
    features = point_query(point, raster, property_name="TEST", geojson_out=True)
    for feature in features:
        assert "TEST" in feature["properties"]
        assert round(feature["properties"]["TEST"]) == 74


def test_point_query_nodata():
    # all nodata, on the grid
    point = "POINT(245309 1000308)"
    val = point_query(point, raster_nodata)[0]
    assert val is None

    # all nodata, off the grid
    point = "POINT(244000 1000308)"
    val = point_query(point, raster_nodata)[0]
    assert val is None
    point = "POINT(244000 1000308)"
    val = point_query(point, raster_nodata, interpolate="nearest")[0]
    assert val is None

    # some nodata, should fall back to nearest
    point = "POINT(245905 1000361)"
    val = point_query(point, raster_nodata, interpolate="nearest")[0]
    assert round(val) == 43
    val = point_query(point, raster_nodata)[0]
    assert round(val) == 43


def test_point_query_corner_nodata():
    """Regression test for #294

    Points on the corner of a pixel bordered by nodata are equidistant
    from every pixel sharing the corner; the pixel with data should win
    over nodata pixels for both interpolation modes.
    """
    import numpy as np
    from rasterio.transform import Affine
    from shapely.geometry import Point

    data = np.array([[0, 0, 0], [0, 1, 0], [0, 0, 0]])
    transform = Affine(1, 0, 0, 0, -1, 3)
    # the four corners of the single valid (center) pixel
    points = [Point(1, 1), Point(2, 1), Point(1, 2), Point(2, 2)]

    for interpolate in ["nearest", "bilinear"]:
        vals = point_query(
            points, data, affine=transform, interpolate=interpolate, nodata=0
        )
        assert vals == [1, 1, 1, 1]

    # midpoint of the valid pixel's edge behaves the same way
    for interpolate in ["nearest", "bilinear"]:
        vals = point_query(
            [Point(1.5, 1)],
            data,
            affine=transform,
            interpolate=interpolate,
            nodata=0,
        )
        assert vals == [1]


def test_point_query_corner_all_nodata():
    """Boundary tie-breaking must not invent data: points whose touching
    pixels are all nodata, and points inside a nodata pixel, return None.
    """
    import numpy as np
    from rasterio.transform import Affine
    from shapely.geometry import Point

    data = np.array([[0, 0, 0], [0, 1, 0], [0, 0, 0]])
    transform = Affine(1, 0, 0, 0, -1, 3)

    for interpolate in ["nearest", "bilinear"]:
        # corner shared only by nodata pixels (and the outside)
        vals = point_query(
            [Point(1, 3)],
            data,
            affine=transform,
            interpolate=interpolate,
            nodata=0,
        )
        assert vals == [None]
        # center of a nodata pixel, not on any boundary
        vals = point_query(
            [Point(0.5, 2.5)],
            data,
            affine=transform,
            interpolate=interpolate,
            nodata=0,
        )
        assert vals == [None]


def test_geom_xys():
    from shapely.geometry import (
        LineString,
        MultiLineString,
        MultiPoint,
        MultiPolygon,
        Point,
        Polygon,
    )

    pt = Point(0, 0)
    assert list(geom_xys(pt)) == [(0, 0)]

    mpt = MultiPoint([(0, 0), (1, 1)])
    assert list(geom_xys(mpt)) == [(0, 0), (1, 1)]

    line = LineString([(0, 0), (1, 1)])
    assert list(geom_xys(line)) == [(0, 0), (1, 1)]

    mline = MultiLineString([((0, 0), (1, 1)), ((-1, 0), (1, 0))])
    assert list(geom_xys(mline)) == [(0, 0), (1, 1), (-1, 0), (1, 0)]

    poly = Polygon([(0, 0), (1, 1), (1, 0), (0, 0)])
    assert list(geom_xys(poly)) == [(0, 0), (1, 1), (1, 0), (0, 0)]

    ring = poly.exterior
    assert list(geom_xys(ring)) == [(0, 0), (1, 1), (1, 0), (0, 0)]

    mpoly = MultiPolygon([poly, Polygon([(2, 2), (3, 3), (3, 2)])])
    assert list(geom_xys(mpoly)) == [
        (0, 0),
        (1, 1),
        (1, 0),
        (0, 0),
        (2, 2),
        (3, 3),
        (3, 2),
        (2, 2),
    ]

    mpt3d = MultiPoint([(0, 0, 1), (1, 1, 2)])
    assert list(geom_xys(mpt3d)) == [(0, 0), (1, 1)]


# TODO #  gen_point_query(interpolation="fake")
# TODO #  gen_point_query(interpolation="bilinear")
# TODO #  gen_point_query(<features_without_props>)


@pytest.mark.filterwarnings("error:Use .*matmul:PendingDeprecationWarning")
def test_affine_point_operations():
    transform = Affine(2, 0, 10, 0, -3, 20)
    assert window_bounds(((1, 3), (1, 4)), transform) == (12, 11, 18, 17)

    with Raster(np.arange(16).reshape(4, 4), affine=transform, nodata=-1) as raster:
        assert raster.index(14.5, 16.25) == (1, 2)
        window = raster.read(window=((1, 3), (1, 4)))
        np.testing.assert_array_equal(window.array, [[5, 6, 7], [9, 10, 11]])
        assert (window.affine.c, window.affine.f) == (12, 17)

    window, unitxy = point_window_unitxy(14.5, 16.25, transform)
    assert window == ((0, 2), (1, 3))
    assert unitxy == pytest.approx((0.75, 0.25))
