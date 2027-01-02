# test zonal stats
import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
import simplejson
from affine import Affine
from shapely.geometry import Polygon

from rasterstats import gen_zonal_stats, raster_stats, zonal_stats
from rasterstats.io import read_featurecollection, read_features
from rasterstats.utils import VALID_STATS

data_dir = Path(__file__).parent / "data"
raster = data_dir / "slope.tif"


def test_main():
    polygons = data_dir / "polygons.shp"
    stats = zonal_stats(polygons, raster)
    for key in ["count", "min", "max", "mean"]:
        assert key in stats[0]
    assert len(stats) == 2
    assert stats[0]["count"] == 75
    assert stats[1]["count"] == 50
    assert round(stats[0]["mean"], 2) == 14.66


# remove after band_num alias is removed
def test_band_alias():
    polygons = data_dir / "polygons.shp"
    stats_a = zonal_stats(polygons, raster)
    stats_b = zonal_stats(polygons, raster, band=1)
    with pytest.deprecated_call():
        stats_c = zonal_stats(polygons, raster, band_num=1)
    assert stats_a[0]["count"] == stats_b[0]["count"] == stats_c[0]["count"]


def test_zonal_global_extent():
    polygons = data_dir / "polygons.shp"
    stats = zonal_stats(polygons, raster)
    global_stats = zonal_stats(polygons, raster, global_src_extent=True)
    assert stats == global_stats


def test_zonal_nodata():
    polygons = data_dir / "polygons.shp"
    stats = zonal_stats(polygons, raster, nodata=0)
    assert len(stats) == 2
    assert stats[0]["count"] == 75
    assert stats[1]["count"] == 50


def test_doesnt_exist():
    nonexistent = data_dir / "DOESNOTEXIST.shp"
    with pytest.raises(ValueError):
        zonal_stats(nonexistent, raster)


def test_nonsense():
    polygons = data_dir / "polygons.shp"
    with pytest.raises(ValueError):
        zonal_stats("blaghrlargh", raster)
    with pytest.raises(OSError):
        zonal_stats(polygons, "blercherlerch")
    with pytest.raises(ValueError):
        zonal_stats(["blaghrlargh"], raster)


# Different geometry types
def test_points():
    points = data_dir / "points.shp"
    stats = zonal_stats(points, raster)
    # three features
    assert len(stats) == 3
    # three pixels
    assert sum([x["count"] for x in stats]) == 3
    assert round(stats[0]["mean"], 3) == 11.386
    assert round(stats[1]["mean"], 3) == 35.547


def test_points_categorical():
    points = data_dir / "points.shp"
    categorical_raster = data_dir / "slope_classes.tif"
    stats = zonal_stats(points, categorical_raster, categorical=True)
    # three features
    assert len(stats) == 3
    assert "mean" not in stats[0]
    assert stats[0][1.0] == 1
    assert stats[1][2.0] == 1


def test_points_tall_pixels():
    # pixels much taller than wide, e.g. a distance/time section
    arr = np.arange(8, dtype="float64").reshape(2, 4)
    affine = Affine(1, 0, 0, 0, -100, 200)
    stats = zonal_stats("POINT(2.5 50)", arr, affine=affine, nodata=-999)
    assert stats == [{"count": 1, "min": 6.0, "max": 6.0, "mean": 6.0}]


def test_lines():
    lines = data_dir / "lines.shp"
    stats = zonal_stats(lines, raster)
    assert len(stats) == 2
    assert stats[0]["count"] == 58
    assert stats[1]["count"] == 32


# Test multigeoms
def test_multipolygons():
    multipolygons = data_dir / "multipolygons.shp"
    stats = zonal_stats(multipolygons, raster)
    assert len(stats) == 1
    assert stats[0]["count"] == 125


def test_multilines():
    multilines = data_dir / "multilines.shp"
    stats = zonal_stats(multilines, raster)
    assert len(stats) == 1
    # can differ slightly based on platform/gdal version
    assert stats[0]["count"] in [89, 90]


def test_multipoints():
    multipoints = data_dir / "multipoints.shp"
    stats = zonal_stats(multipoints, raster)
    assert len(stats) == 1
    assert stats[0]["count"] == 3


def test_categorical():
    polygons = data_dir / "polygons.shp"
    categorical_raster = data_dir / "slope_classes.tif"
    stats = zonal_stats(polygons, categorical_raster, categorical=True)
    assert len(stats) == 2
    assert stats[0][1.0] == 75
    assert 5.0 in stats[1]


def test_categorical_map():
    polygons = data_dir / "polygons.shp"
    categorical_raster = data_dir / "slope_classes.tif"
    catmap = {5.0: "cat5"}
    stats = zonal_stats(
        polygons, categorical_raster, categorical=True, category_map=catmap
    )
    assert len(stats) == 2
    assert stats[0][1.0] == 75
    assert 5.0 not in stats[1]
    assert "cat5" in stats[1]


def test_categorical_map_shared_name():
    # Pixels of every raster value mapped to the same name are counted together
    array = np.array([[41, 41, 41, 41], [42, 42, 42, 43], [43, 11, 11, 21]])
    polygon = Polygon([(0, 0), (4, 0), (4, 3), (0, 3)])
    stats = zonal_stats(
        polygon,
        array,
        affine=Affine(1, 0, 0, 0, -1, 3),
        nodata=0,
        categorical=True,
        category_map={41: "forest", 42: "forest", 43: "forest", 11: "water"},
    )
    assert stats == [{"forest": 9, "water": 2, 21: 1}]


def test_specify_stats_list():
    polygons = data_dir / "polygons.shp"
    stats = zonal_stats(polygons, raster, stats=["min", "max"])
    assert sorted(stats[0].keys()) == sorted(["min", "max"])
    assert "count" not in list(stats[0].keys())


def test_specify_all_stats():
    polygons = data_dir / "polygons.shp"
    stats = zonal_stats(polygons, raster, stats="ALL")
    assert sorted(stats[0].keys()) == sorted(VALID_STATS)
    stats = zonal_stats(polygons, raster, stats="*")
    assert sorted(stats[0].keys()) == sorted(VALID_STATS)


def test_specify_stats_string():
    polygons = data_dir / "polygons.shp"
    stats = zonal_stats(polygons, raster, stats="min max")
    assert sorted(stats[0].keys()) == sorted(["min", "max"])
    assert "count" not in list(stats[0].keys())


def test_specify_stats_invalid():
    polygons = data_dir / "polygons.shp"
    with pytest.raises(ValueError):
        zonal_stats(polygons, raster, stats="foo max")


def test_optional_stats():
    polygons = data_dir / "polygons.shp"
    stats = zonal_stats(polygons, raster, stats="min max sum majority median std")
    assert stats[0]["min"] <= stats[0]["median"] <= stats[0]["max"]


def test_range():
    polygons = data_dir / "polygons.shp"
    stats = zonal_stats(polygons, raster, stats="range min max")
    for stat in stats:
        assert stat["range"] == stat["max"] - stat["min"]
    ranges = [x["range"] for x in stats]
    # without min/max specified
    stats = zonal_stats(polygons, raster, stats="range")
    assert "min" not in stats[0]
    assert ranges == [x["range"] for x in stats]


def test_nodata():
    polygons = data_dir / "polygons.shp"
    categorical_raster = data_dir / "slope_classes.tif"
    stats = zonal_stats(
        polygons, categorical_raster, stats="*", categorical=True, nodata=1.0
    )
    assert stats[0]["majority"] is None
    assert stats[0]["count"] == 0  # no pixels; they're all null
    assert stats[1]["minority"] == 2.0
    assert stats[1]["count"] == 49  # used to be 50 if we allowed 1.0
    assert "1.0" not in stats[0]


def test_dataset_mask():
    polygons = data_dir / "polygons.shp"
    raster = data_dir / "dataset_mask.tif"
    stats = zonal_stats(polygons, raster, stats="*")
    assert stats[0]["count"] == 75
    assert stats[1]["count"] == 0


def test_partial_overlap():
    polygons = data_dir / "polygons_partial_overlap.shp"
    stats = zonal_stats(polygons, raster, stats="count")
    for res in stats:
        # each polygon should have at least a few pixels overlap
        assert res["count"] > 0


def test_no_overlap():
    polygons = data_dir / "polygons_no_overlap.shp"
    stats = zonal_stats(polygons, raster, stats="count")
    for res in stats:
        # no polygon should have any overlap
        assert res["count"] == 0


def test_disjoint_zone_skips_read(monkeypatch):
    def unexpected_read(*args, **kwargs):
        pytest.fail("A disjoint zone does not need a raster window")

    monkeypatch.setattr("rasterstats.main.Raster.read", unexpected_read)
    polygons = data_dir / "polygons_no_overlap.shp"
    with pytest.warns(UserWarning, match="Geometry does not overlap with raster"):
        result = zonal_stats(polygons, raster, stats="count mean sum", prefix="z_")
    assert result
    assert all(row == {"z_count": 0, "z_mean": None, "z_sum": None} for row in result)


def test_disjoint_zone_properties_out():
    feature = {
        "type": "Feature",
        "properties": {"name": "a", "count": 7},
        "geometry": Polygon([(3, 0), (5, 0), (5, 2), (3, 2)]).__geo_interface__,
    }
    no_properties = {**feature, "properties": None}
    result = zonal_stats(
        [feature, no_properties],
        np.arange(9).reshape(3, 3),
        affine=Affine(1, 0, 0, 0, -1, 3),
        nodata=-1,
        stats="count mean",
        properties_out=True,
    )
    assert result == [
        {"name": "a", "count": 0, "mean": None},
        {"count": 0, "mean": None},
    ]
    assert feature["properties"] == {"name": "a", "count": 7}


def test_disjoint_zone_pixel_stats():
    array = np.arange(9).reshape(3, 3)
    transform = Affine(1, 0, 0, 0, -1, 3)
    polygon = Polygon([(3, 0), (5, 0), (5, 2), (3, 2)])
    result = zonal_stats(
        polygon, array, affine=transform, nodata=-1, stats="count nodata nan"
    )
    assert result == [{"count": 0, "nodata": 4, "nan": 0}]
    with pytest.raises(ValueError, match="boundless reads are disabled"):
        zonal_stats(polygon, array, affine=transform, boundless=False)


def test_all_touched():
    polygons = data_dir / "polygons.shp"
    stats = zonal_stats(polygons, raster, all_touched=True)
    assert stats[0]["count"] == 95  # 75 if ALL_TOUCHED=False
    assert stats[1]["count"] == 73  # 50 if ALL_TOUCHED=False


def test_ndarray_without_affine():
    with rasterio.open(raster) as src:
        polygons = data_dir / "polygons.shp"
        with pytest.raises(ValueError):
            zonal_stats(polygons, src.read(1))  # needs affine kwarg


def _assert_dict_eq(a, b):
    """Assert that dicts a and b similar within floating point precision"""
    err = 1e-5
    for k in set(a.keys()).union(set(b.keys())):
        if a[k] == b[k]:
            continue
        try:
            if abs(a[k] - b[k]) > err:
                raise AssertionError(f"{k}: {a[k]} != {b[k]}")
        except TypeError:  # can't take abs, nan
            raise AssertionError(f"{a[k]} != {b[k]}")


def test_ndarray():
    with rasterio.open(raster) as src:
        arr = src.read(1)
        affine = src.transform

    polygons = data_dir / "polygons.shp"
    stats = zonal_stats(polygons, arr, affine=affine)
    stats2 = zonal_stats(polygons, raster)
    for s1, s2 in zip(stats, stats2):
        _assert_dict_eq(s1, s2)
    with pytest.raises(AssertionError):
        _assert_dict_eq(stats[0], stats[1])
    assert stats[0]["count"] == 75
    assert stats[1]["count"] == 50

    points = data_dir / "points.shp"
    stats = zonal_stats(points, arr, affine=affine)
    assert stats == zonal_stats(points, raster)
    assert sum([x["count"] for x in stats]) == 3
    assert round(stats[0]["mean"], 3) == 11.386
    assert round(stats[1]["mean"], 3) == 35.547


def test_alias():
    polygons = data_dir / "polygons.shp"
    stats = zonal_stats(polygons, raster)
    with pytest.deprecated_call():
        stats2 = raster_stats(polygons, raster)
    assert stats == stats2


def test_add_stats():
    polygons = data_dir / "polygons.shp"

    def mymean(x):
        return np.ma.mean(x, dtype=np.float64)

    stats = zonal_stats(polygons, raster, add_stats={"mymean": mymean})
    for i in range(len(stats)):
        assert stats[i]["mean"] == stats[i]["mymean"]


def test_add_stats_prop():
    polygons = data_dir / "polygons.shp"

    def mymean_prop(x, prop):
        return np.ma.mean(x, dtype=np.float64) * prop["id"]

    stats = zonal_stats(polygons, raster, add_stats={"mymean_prop": mymean_prop})
    for i in range(len(stats)):
        assert stats[i]["mymean_prop"] == stats[i]["mean"] * (i + 1)


def test_add_stats_prop_and_array():
    polygons = data_dir / "polygons.shp"

    def mymean_prop_and_array(x, prop, rv_array):
        # confirm that the object exists and is accessible.
        assert rv_array is not None
        return np.ma.mean(x, dtype=np.float64) * prop["id"]

    stats = zonal_stats(
        polygons, raster, add_stats={"mymean_prop_and_array": mymean_prop_and_array}
    )
    for i in range(len(stats)):
        assert stats[i]["mymean_prop_and_array"] == stats[i]["mean"] * (i + 1)


def test_mini_raster():
    polygons = data_dir / "polygons.shp"
    stats = zonal_stats(polygons, raster, raster_out=True)
    stats2 = zonal_stats(
        polygons,
        stats[0]["mini_raster_array"],
        raster_out=True,
        affine=stats[0]["mini_raster_affine"],
    )
    assert (
        stats[0]["mini_raster_array"] == stats2[0]["mini_raster_array"]
    ).sum() == stats[0]["count"]


def test_percentile_good():
    polygons = data_dir / "polygons.shp"
    stats = zonal_stats(polygons, raster, stats="median percentile_50 percentile_90")
    assert "percentile_50" in stats[0].keys()
    assert "percentile_90" in stats[0].keys()
    assert stats[0]["percentile_50"] == stats[0]["median"]
    assert stats[0]["percentile_50"] <= stats[0]["percentile_90"]


def test_zone_func_has_return():
    def example_zone_func(zone_arr):
        return np.ma.masked_array(np.full(zone_arr.shape, 1))

    polygons = data_dir / "polygons.shp"
    stats = zonal_stats(polygons, raster, zone_func=example_zone_func)
    assert stats[0]["max"] == 1
    assert stats[0]["min"] == 1
    assert stats[0]["mean"] == 1


def test_zone_func_changes_dtype():
    # Scaling integer pixels produces fractions that an integer sum would lose.
    array = np.array([[1, 2], [3, -1]], dtype="int16")
    polygon = Polygon([(0, 0), (0, 2), (2, 2), (2, 0)])
    stats = zonal_stats(
        polygon,
        array,
        affine=Affine(1, 0, 0, 0, -1, 2),
        nodata=-1,
        zone_func=lambda zone: zone / 10,
        stats="mean sum",
    )[0]

    assert stats["mean"] == pytest.approx(0.2)
    assert stats["sum"] == pytest.approx(0.6)


def test_zone_func_good():
    def example_zone_func(zone_arr):
        zone_arr[:] = 0

    polygons = data_dir / "polygons.shp"
    stats = zonal_stats(polygons, raster, zone_func=example_zone_func)
    assert stats[0]["max"] == 0
    assert stats[0]["min"] == 0
    assert stats[0]["mean"] == 0


def test_zone_func_bad():
    not_a_func = "jar jar binks"
    polygons = data_dir / "polygons.shp"
    with pytest.raises(TypeError):
        zonal_stats(polygons, raster, zone_func=not_a_func)


def test_percentile_nodata():
    polygons = data_dir / "polygons.shp"
    categorical_raster = data_dir / "slope_classes.tif"
    # By setting nodata to 1, one of our polygons is within the raster extent
    # but has an empty masked array
    stats = zonal_stats(polygons, categorical_raster, stats=["percentile_90"], nodata=1)
    assert "percentile_90" in stats[0].keys()
    assert [None, 5.0] == [x["percentile_90"] for x in stats]


def test_percentile_bad():
    polygons = data_dir / "polygons.shp"
    with pytest.raises(ValueError):
        zonal_stats(polygons, raster, stats="percentile_101")


def test_json_serializable():
    polygons = data_dir / "polygons.shp"
    stats = zonal_stats(
        polygons, raster, stats=VALID_STATS + ["percentile_90"], categorical=True
    )
    try:
        json.dumps(stats)
        simplejson.dumps(stats)
    except TypeError:
        pytest.fail("zonal_stats returned a list that wasn't JSON-serializable")


def test_direct_features_collections():
    polygons = data_dir / "polygons.shp"
    features = read_features(polygons)
    collection = read_featurecollection(polygons)

    stats_direct = zonal_stats(polygons, raster)
    stats_features = zonal_stats(features, raster)
    stats_collection = zonal_stats(collection, raster)

    assert stats_direct == stats_features == stats_collection


def test_all_nodata():
    polygons = data_dir / "polygons.shp"
    raster = data_dir / "all_nodata.tif"
    stats = zonal_stats(polygons, raster, stats=["nodata", "count"])
    assert stats[0]["nodata"] == 75
    assert stats[0]["count"] == 0
    assert stats[1]["nodata"] == 50
    assert stats[1]["count"] == 0


def test_some_nodata():
    polygons = data_dir / "polygons.shp"
    raster = data_dir / "slope_nodata.tif"
    stats = zonal_stats(polygons, raster, stats=["nodata", "count"])
    assert stats[0]["nodata"] == 36
    assert stats[0]["count"] == 39
    assert stats[1]["nodata"] == 19
    assert stats[1]["count"] == 31


# update this if nan end up being incorporated into nodata
def test_nan_nodata():
    polygon = Polygon([[0, 0], [2, 0], [2, 2], [0, 2]])
    arr = np.array([[np.nan, 12.25], [-999, 12.75]])
    affine = Affine(1, 0, 0, 0, -1, 2)

    stats = zonal_stats(
        polygon, arr, affine=affine, nodata=-999, stats="nodata count sum mean min max"
    )

    assert stats[0]["nodata"] == 1
    assert stats[0]["count"] == 2
    assert stats[0]["mean"] == 12.5
    assert stats[0]["min"] == 12.25
    assert stats[0]["max"] == 12.75


def test_masked_ndarray_excludes_source_mask():
    polygon = Polygon([[0, 0], [2, 0], [2, 2], [0, 2]])
    arr = np.ma.array([[1, 100], [-999, 3]], mask=[[False, True], [False, False]])
    affine = Affine(1, 0, 0, 0, -1, 2)

    stats = zonal_stats(
        polygon, arr, affine=affine, nodata=-999, stats="count sum mean nodata"
    )[0]

    assert stats == {"count": 2, "sum": 4.0, "mean": 2.0, "nodata": 1.0}


def test_masked_ndarray_excludes_masked_nodata_and_nan():
    polygon = Polygon([[0, 0], [2, 0], [2, 2], [0, 2]])
    arr = np.ma.array(
        [[1.0, np.nan], [-999.0, 3.0]],
        mask=[[False, True], [True, False]],
    )
    affine = Affine(1, 0, 0, 0, -1, 2)

    stats = zonal_stats(
        polygon, arr, affine=affine, nodata=-999, stats="count sum nodata nan"
    )[0]

    assert stats == {"count": 2, "sum": 4.0, "nodata": 0.0, "nan": 0}


def test_masked_ndarray_with_every_pixel_masked():
    polygon = Polygon([[0, 0], [2, 0], [2, 2], [0, 2]])
    arr = np.ma.array([[1, 2], [3, 4]], mask=True)
    affine = Affine(1, 0, 0, 0, -1, 2)

    stats = zonal_stats(
        polygon, arr, affine=affine, nodata=-999, stats="count mean nodata"
    )[0]

    assert stats == {"count": 0, "mean": None, "nodata": 0.0}


def test_some_nodata_ndarray():
    polygons = data_dir / "polygons.shp"
    raster = data_dir / "slope_nodata.tif"
    with rasterio.open(raster) as src:
        arr = src.read(1)
        affine = src.transform

    # without nodata
    stats = zonal_stats(polygons, arr, affine=affine, stats=["nodata", "count", "min"])
    assert stats[0]["min"] == -9999.0
    assert stats[0]["nodata"] == 0
    assert stats[0]["count"] == 75

    # with nodata
    stats = zonal_stats(
        polygons, arr, affine=affine, nodata=-9999.0, stats=["nodata", "count", "min"]
    )
    assert stats[0]["min"] >= 0.0
    assert stats[0]["nodata"] == 36
    assert stats[0]["count"] == 39


def test_transform():
    with rasterio.open(raster) as src:
        arr = src.read(1)
        affine = src.transform
    polygons = data_dir / "polygons.shp"

    stats = zonal_stats(polygons, arr, affine=affine)
    with pytest.deprecated_call():
        stats2 = zonal_stats(polygons, arr, transform=affine.to_gdal())
    assert stats == stats2


def test_prefix():
    polygons = data_dir / "polygons.shp"
    stats = zonal_stats(polygons, raster, prefix="TEST")
    for key in ["count", "min", "max", "mean"]:
        assert key not in stats[0]
    for key in ["TESTcount", "TESTmin", "TESTmax", "TESTmean"]:
        assert key in stats[0]


def test_geojson_out():
    polygons = data_dir / "polygons.shp"
    features = zonal_stats(polygons, raster, geojson_out=True)
    for feature in features:
        assert feature["type"] == "Feature"
        assert "id" in feature["properties"]  # from orig
        assert "count" in feature["properties"]  # from zonal stats


def test_properties_out():
    polygons = data_dir / "polygons.shp"
    rows = zonal_stats(polygons, raster, stats="count", properties_out=True)
    assert rows == [{"id": 1, "count": 75}, {"id": 2, "count": 50}]


def test_properties_out_no_overlap():
    polygons = data_dir / "polygons_no_overlap.shp"
    rows = zonal_stats(polygons, raster, stats="count", properties_out=True)
    assert rows == [{"id": i, "count": 0} for i in range(9)]


@pytest.mark.parametrize(
    "properties, prefix, expected",
    [
        (None, None, {"count": 4}),
        ({"name": "a", "count": 42}, None, {"name": "a", "count": 4}),
        ({"count": 42}, "zone_", {"count": 42, "zone_count": 4}),
    ],
)
def test_properties_out_keeps_input(properties, prefix, expected):
    geometry = Polygon([[0, 0], [0, 2], [2, 2], [2, 0]]).__geo_interface__
    feature = {"type": "Feature", "properties": properties, "geometry": geometry}
    original = dict(properties) if properties else None
    rows = gen_zonal_stats(
        [feature],
        np.ones((2, 2)),
        affine=Affine(1, 0, 0, 0, -1, 2),
        stats="count",
        prefix=prefix,
        properties_out=True,
    )
    assert list(rows) == [expected]
    assert feature["properties"] == original


def test_conflicting_output_options():
    with pytest.raises(ValueError, match="geojson_out and properties_out"):
        zonal_stats(
            data_dir / "polygons.shp", raster, geojson_out=True, properties_out=True
        )


# do not think this is actually testing the line i wanted it to
# since the read_features func for this data type is generating
# the properties field
def test_geojson_out_with_no_properties():
    polygon = Polygon([[0, 0], [0, 0.5], [1, 1.5], [1.5, 2], [2, 2], [2, 0]])
    arr = np.array([[100, 1], [100, 1]])
    affine = Affine(1, 0, 0, 0, -1, 2)

    stats = zonal_stats(polygon, arr, affine=affine, geojson_out=True)
    assert "properties" in stats[0]
    for key in ["count", "min", "max", "mean"]:
        assert key in stats[0]["properties"]

    assert stats[0]["properties"]["mean"] == 34


@pytest.mark.parametrize("properties", [{"name": "a"}, None])
def test_geojson_out_keeps_input(properties):
    original = {**properties} if properties else None
    geometry = Polygon([[0, 0], [0, 2], [2, 2], [2, 0]]).__geo_interface__
    feature = {"type": "Feature", "properties": properties, "geometry": geometry}
    collection = {"type": "FeatureCollection", "features": [feature]}
    kwargs = dict(affine=Affine(1, 0, 0, 0, -1, 2), stats="mean", geojson_out=True)

    first = zonal_stats(collection, np.full((2, 2), 1.0), **kwargs)
    second = zonal_stats(collection, np.full((2, 2), 20.0), **kwargs)
    assert first[0]["properties"] == {**(original or {}), "mean": 1.0}
    assert second[0]["properties"] == {**(original or {}), "mean": 20.0}
    assert feature["properties"] == original


# remove when copy_properties alias is removed
def test_copy_properties_warn():
    polygons = data_dir / "polygons.shp"
    # run once to trigger any other unrelated deprecation warnings
    # so the test does not catch them instead
    stats_a = zonal_stats(polygons, raster)
    with pytest.deprecated_call():
        stats_b = zonal_stats(polygons, raster, copy_properties=True)
    assert stats_a == stats_b


def test_nan_counts():
    from affine import Affine

    transform = Affine(1, 0, 1, 0, -1, 3)

    data = np.array([[np.nan, np.nan, np.nan], [0, 0, 0], [1, 4, 5]])

    # geom extends an additional row to left
    geom = "POLYGON ((1 0, 4 0, 4 3, 1 3, 1 0))"

    # nan stat is requested
    stats = zonal_stats(geom, data, affine=transform, nodata=0.0, stats="*")

    for res in stats:
        assert res["count"] == 3  # 3 pixels of valid data
        assert res["nodata"] == 3  # 3 pixels of nodata
        assert res["nan"] == 3  # 3 pixels of nans

    # nan are ignored if nan stat is not requested
    stats = zonal_stats(geom, data, affine=transform, nodata=0.0, stats="count nodata")

    for res in stats:
        assert res["count"] == 3  # 3 pixels of valid data
        assert res["nodata"] == 3  # 3 pixels of nodata
        assert "nan" not in res


def test_zonal_stats_chunk_size_stats():
    """chunk_size= flows all the way through to _pyogrio_generator."""
    polygons = data_dir / "polygons.shp"
    default_stats = zonal_stats(polygons, raster)
    chunked_stats = zonal_stats(polygons, raster, chunk_size=1)
    assert default_stats == chunked_stats


# Optional tests
def test_geodataframe_zonal():
    gpd = pytest.importorskip("geopandas")

    polygons = data_dir / "polygons.shp"
    df = gpd.read_file(polygons)
    if not hasattr(df, "__geo_interface__"):
        pytest.skip("This version of geopandas doesn't support df.__geo_interface__")

    expected = zonal_stats(polygons, raster)
    assert zonal_stats(df, raster) == expected


# TODO #  gen_zonal_stats(<features_without_props>)
# TODO #  gen_zonal_stats(stats=nodata)
# TODO #  gen_zonal_stats(transform AND affine>)


def test_float32_accumulation():
    # Each pixel is finite, but their sum exceeds the float32 range.
    array = np.array([[2e38, 1e38], [1e38, -999]], dtype="float32")
    polygon = Polygon([(0, 0), (0, 2), (2, 2), (2, 0)])
    stats = zonal_stats(
        polygon,
        array,
        affine=Affine(1, 0, 0, 0, -1, 2),
        nodata=-999,
        stats="mean sum std",
    )[0]

    valid = array[array != -999].astype("float64")
    assert stats["mean"] == pytest.approx(valid.mean())
    assert stats["sum"] == pytest.approx(valid.sum())
    assert stats["std"] == pytest.approx(valid.std())


@pytest.mark.parametrize("use_file", [False, True])
@pytest.mark.parametrize("has_nan", [False, True])
@pytest.mark.filterwarnings(
    "error:Warning.*converting a masked element to nan:UserWarning"
)
def test_empty_rasterization_counts(tmp_path, use_file, has_nan):
    transform = Affine(1, 0, 0, 0, -1, 2)
    polygon = Polygon([(0.1, 0.1), (0.2, 0.1), (0.2, 1.9), (0.1, 1.9)])
    array = np.array([[np.nan if has_nan else 1, 2], [3, -999]])
    original = array.copy()
    source = array
    if use_file:
        source = tmp_path / "thin.tif"
        with rasterio.open(
            source,
            "w",
            driver="GTiff",
            height=2,
            width=2,
            count=1,
            dtype=array.dtype,
            transform=transform,
            crs="EPSG:4326",
            nodata=-999,
        ) as dataset:
            dataset.write(array, 1)

    stats = zonal_stats(
        polygon,
        source,
        affine=transform,
        nodata=-999,
        stats="count nodata nan min max mean",
    )[0]
    assert stats == {
        "count": 0,
        "nodata": 0,
        "nan": 0,
        "min": None,
        "max": None,
        "mean": None,
    }
    assert type(stats["count"]) is int
    assert type(stats["nodata"]) is float

    # No pixel center is inside the thin strip; all_touched selects column zero.
    touched = zonal_stats(
        polygon,
        source,
        affine=transform,
        nodata=-999,
        stats="count nodata nan min max mean",
        all_touched=True,
    )[0]
    assert touched == {
        "count": 1 if has_nan else 2,
        "nodata": 0,
        "nan": int(has_nan),
        "min": 3 if has_nan else 1,
        "max": 3,
        "mean": 3 if has_nan else 2,
    }
    np.testing.assert_array_equal(array, original)


@pytest.mark.parametrize("stat", ["nodata", "nan"])
@pytest.mark.filterwarnings(
    "error:Warning.*converting a masked element to nan:UserWarning"
)
def test_empty_rasterization_optional_count(stat):
    array = np.array([[np.nan, 2], [3, -999]])
    polygon = Polygon([(0.1, 0.1), (0.2, 0.1), (0.2, 1.9), (0.1, 1.9)])
    result = zonal_stats(
        polygon, array, affine=Affine(1, 0, 0, 0, -1, 2), nodata=-999, stats=stat
    )
    assert result == [{stat: 0}]


@pytest.mark.filterwarnings(
    "error:Warning.*converting a masked element to nan:UserWarning"
)
def test_empty_rasterization_geojson_extra_stats():
    polygon = Polygon([(0.1, 0.1), (0.2, 0.1), (0.2, 1.9), (0.1, 1.9)])
    feature = {
        "type": "Feature",
        "geometry": polygon.__geo_interface__,
        "properties": {"name": "thin"},
    }
    result = zonal_stats(
        [feature],
        np.array([[np.nan, 2], [3, -999]]),
        affine=Affine(1, 0, 0, 0, -1, 2),
        nodata=-999,
        stats="count nodata nan",
        categorical=True,
        geojson_out=True,
        add_stats={
            "selected": lambda _values, _properties, selected: int(selected.sum())
        },
    )[0]
    assert result["properties"] == {
        "name": "thin",
        "count": 0,
        "nodata": 0,
        "nan": 0,
        "selected": 0,
    }


@pytest.mark.parametrize("use_file", [False, True])
def test_partial_overlap_without_nodata(tmp_path, use_file):
    # Cells outside the raster extent are nodata, even when the raster has none.
    transform = Affine(1, 0, 0, 0, -1, 3)
    array = np.arange(1, 10, dtype="float32").reshape(3, 3)
    source = array
    if use_file:
        source = tmp_path / "no_nodata.tif"
        with rasterio.open(
            source,
            "w",
            driver="GTiff",
            height=3,
            width=3,
            count=1,
            dtype=array.dtype,
            transform=transform,
        ) as dataset:
            dataset.write(array, 1)

    # Covers the last raster column (3, 6, 9) and one column beyond the extent.
    polygon = Polygon([(2, 0), (4, 0), (4, 3), (2, 3)])
    stats = zonal_stats(polygon, source, affine=transform, stats="count min sum")
    assert stats == [{"count": 3, "min": 3.0, "sum": 18.0}]
