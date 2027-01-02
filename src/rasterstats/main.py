import inspect
import sys
import warnings
from copy import copy

import numpy as np
from affine import Affine
from shapely import Geometry
from shapely.geometry import shape

from rasterstats.io import DEFAULT_CHUNK_SIZE, Raster, bounds_window, read_features
from rasterstats.utils import (
    boxify_points,
    check_stats,
    get_percentile,
    key_assoc_val,
    rasterize_geom,
    remap_categories,
)

try:
    from tqdm import tqdm
except ImportError:
    tqdm = None


def raster_stats(*args, **kwargs):
    """Deprecated. Use zonal_stats instead."""
    warnings.warn(
        "'raster_stats' is an alias to 'zonal_stats' and will disappear in 1.0",
        DeprecationWarning,
    )
    return zonal_stats(*args, **kwargs)


def zonal_stats(*args, **kwargs):
    """The primary zonal statistics entry point.

    All arguments are passed directly to ``gen_zonal_stats``.
    See its docstring for details.

    The only difference is that ``zonal_stats`` will
    return a list rather than a generator."""
    progress = kwargs.get("progress")
    if progress:
        if tqdm is None:
            raise ValueError(
                "You specified progress=True, but tqdm is not installed in "
                "the environment. "
                "You can do pip install rasterstats[progress] to install tqdm!"
            )
        stats = gen_zonal_stats(*args, **kwargs)
        total = len(args[0])
        return [stat for stat in tqdm(stats, total=total)]
    else:
        return list(gen_zonal_stats(*args, **kwargs))


def _empty_stats(stats, prefix=""):
    return {f"{prefix}{stat}": 0 if stat == "count" else None for stat in stats}


def gen_zonal_stats(
    vectors,
    raster,
    layer=0,
    band=1,
    nodata=None,
    affine=None,
    stats=None,
    all_touched=False,
    categorical=False,
    category_map=None,
    add_stats=None,
    zone_func=None,
    raster_out=False,
    prefix=None,
    geojson_out=False,
    boundless=True,
    engine=None,
    chunk_size=DEFAULT_CHUNK_SIZE,
    properties_out=False,
    **kwargs,
):
    """Zonal statistics of raster values aggregated to vector geometries.

    Parameters
    ----------
    vectors : str or PathLike
        Path to an vector source or geo-like python objects.

    raster: array_like, str or PathLike
        NumPy array or path to a GDAL raster source.
        If ndarray is passed, the ``affine`` kwarg is required.

    layer: int or string, optional
        If `vectors` is a path to a fiona source,
        specify the vector layer to use either by name or number.
        defaults to 0

    band: int, optional
        If `raster` is a GDAL source, the band number to use (counting from 1).
        defaults to 1.

    nodata: float, optional
        If `raster` is a GDAL source, this value overrides any NODATA value
        specified in the file's metadata.
        If `None`, the file's metadata's NODATA value (if any) will be used.
        defaults to `None`.

    affine: Affine instance
        required only for ndarrays, otherwise it is read from src

    stats:  list of str, or space-delimited str, optional
        Which statistics to calculate for each zone.
        All possible choices are listed in ``utils.VALID_STATS``.
        defaults to ``DEFAULT_STATS``, a subset of these.

    all_touched: bool, optional
        Whether to include every raster cell touched by a geometry, or only
        those having a center point within the polygon.
        defaults to `False`

    categorical: bool, optional

    category_map: dict
        A dictionary mapping raster values to human-readable categorical names.
        Only applies when categorical is True

    add_stats: dict
        with names and functions of additional stats to compute, optional

    zone_func: callable
        function to apply to zone ndarray prior to computing stats

    raster_out: boolean
        Include the masked numpy array for each feature?, optional

        Each feature dictionary will have the following additional keys:
        mini_raster_array: The clipped and masked numpy array
        mini_raster_affine: Affine transformation
        mini_raster_nodata: NoData Value

    prefix: string
        add a prefix to the keys (default: None)

    geojson_out: boolean
        Return list of GeoJSON-like features (default: False)
        Original feature geometry and properties will be retained
        with zonal stats appended as additional properties.
        Use with `prefix` to ensure unique and meaningful property names.

    boundless: boolean
        Allow features that extend beyond the raster dataset's extent, default: True
        Cells outside dataset extents are treated as nodata.

    engine : {"pyogrio", "fiona"} or None, optional
        Backend to use when reading file-based vector sources.
        ``None`` selects the default engine (``"pyogrio"``).
        Pass ``"fiona"`` to opt in to the fiona backend
        (requires ``pip install rasterstats[fiona]``).

    chunk_size : int, optional
        Number of features to read per batch when using the pyogrio engine.
        Reduce this value to lower peak memory usage for datasets with
        large, vertex-dense geometries. Default: ``DEFAULT_CHUNK_SIZE``.
        Has no effect when ``engine='fiona'`` or when ``vectors`` is not a
        file path.

    properties_out: boolean
        Include the original feature properties alongside the statistics
        without returning the geometry (default: False). Statistics replace
        properties with the same name. Use ``prefix`` to avoid collisions.
        Cannot be combined with ``geojson_out``.

    Returns
    -------
    generator of dicts (if geojson_out is False)
        Each item corresponds to a single vector feature and
        contains the requested stats and, if ``properties_out`` is True,
        the original feature properties.

    generator of geojson features (if geojson_out is True)
        GeoJSON-like Feature as python dict
    """
    if geojson_out and properties_out:
        raise ValueError("geojson_out and properties_out are mutually exclusive")

    stats, run_count = check_stats(stats, categorical)

    # Handle 1.0 deprecations
    transform = kwargs.get("transform")
    if transform:
        warnings.warn(
            "GDAL-style transforms will disappear in 1.0. "
            "Use affine=Affine.from_gdal(*transform) instead",
            DeprecationWarning,
        )
        if not affine:
            affine = Affine.from_gdal(*transform)

    cp = kwargs.get("copy_properties")
    if cp:
        warnings.warn(
            "Use `geojson_out` to preserve feature properties", DeprecationWarning
        )

    band_num = kwargs.get("band_num")
    if band_num:
        warnings.warn("Use `band` to specify band number", DeprecationWarning)
        band = band_num

    with Raster(raster, affine, nodata, band) as rast:
        # A disjoint window contains only padding. Pixel counts, callbacks and
        # mini-rasters still need the actual window and rasterized geometry.
        skip_disjoint = (
            boundless
            and not (raster_out or geojson_out)
            and add_stats is None
            and zone_func is None
            and "nodata" not in stats
            and "nan" not in stats
            and len(rast.shape) == 2
            and rast.affine.b == rast.affine.d == 0
            and (
                rast.src is None or (isinstance(band, int) and band in rast.src.indexes)
            )
        )
        features_iter = read_features(
            vectors, layer, engine=engine, chunk_size=chunk_size
        )
        for _, feat in enumerate(features_iter):
            geom = feat["geometry"]
            if not isinstance(geom, Geometry):
                geom = shape(geom)

            if "Point" in geom.geom_type:
                geom = boxify_points(geom, rast)

            window = bounds_window(geom.bounds, rast.affine)
            if skip_disjoint:
                (top, bottom), (left, right) = window
                height, width = rast.shape
                if (
                    top < bottom
                    and left < right
                    and (top >= height or left >= width or bottom <= 0 or right <= 0)
                ):
                    warnings.warn(
                        "Geometry does not overlap with raster, "
                        "this may indicate a spatial referencing mismatch",
                        stacklevel=2,
                    )
                    feature_stats = _empty_stats(
                        stats, "" if prefix is None else prefix
                    )
                    if properties_out:
                        feature_stats = {
                            **(feat.get("properties") or {}),
                            **feature_stats,
                        }
                    yield feature_stats
                    continue

            fsrc = rast.read(window=window, boundless=boundless)

            # rasterized geometry
            rv_array = rasterize_geom(geom, like=fsrc, all_touched=all_touched)

            # nodata mask
            isnodata = fsrc.array == fsrc.nodata

            # add nan mask (if necessary)
            has_nan = np.issubdtype(fsrc.array.dtype, np.floating) and np.isnan(
                fsrc.array.min()
            )
            if has_nan:
                isnodata = isnodata | np.isnan(fsrc.array)

            # Mask the source data array
            # mask everything that is not a valid value or not within our geom
            source_mask = np.ma.getmaskarray(fsrc.array)
            masked = np.ma.MaskedArray(
                fsrc.array, mask=(source_mask | isnodata | ~rv_array)
            )

            # execute zone_func on masked zone ndarray
            if zone_func is not None:
                if not callable(zone_func):
                    raise TypeError(
                        "zone_func must be a callable function "
                        "which accepts a single `zone_array` arg."
                    )
                value = zone_func(masked)

                # check if zone_func has return statement
                if value is not None:
                    masked = value

            # Accumulate small floats in float64 so finite pixels don't overflow
            # when summed. Keep the original pixel dtype for custom statistics.
            float_dtype = None
            if np.issubdtype(masked.dtype, np.floating) and masked.dtype.itemsize < 8:
                float_dtype = np.float64
            if sys.maxsize > 2**32 and issubclass(masked.dtype.type, np.integer):
                accum_dtype = "int64"
            else:
                accum_dtype = float_dtype

            if masked.compressed().size == 0:
                feature_stats = _empty_stats(stats)
            else:
                if run_count:
                    keys, counts = np.unique(masked.compressed(), return_counts=True)
                    pixel_count = dict(
                        zip([k.item() for k in keys], [c.item() for c in counts])
                    )

                if categorical:
                    feature_stats = dict(pixel_count)
                    if category_map:
                        feature_stats = remap_categories(category_map, feature_stats)
                else:
                    feature_stats = {}

                if "min" in stats:
                    feature_stats["min"] = float(masked.min())
                if "max" in stats:
                    feature_stats["max"] = float(masked.max())
                if "mean" in stats:
                    feature_stats["mean"] = float(masked.mean(dtype=accum_dtype))
                if "count" in stats:
                    feature_stats["count"] = int(masked.count())
                # optional
                if "sum" in stats:
                    feature_stats["sum"] = float(masked.sum(dtype=accum_dtype))
                if "std" in stats:
                    feature_stats["std"] = float(masked.std(dtype=float_dtype))
                if "median" in stats:
                    feature_stats["median"] = float(np.median(masked.compressed()))
                if "majority" in stats:
                    feature_stats["majority"] = float(key_assoc_val(pixel_count, max))
                if "minority" in stats:
                    feature_stats["minority"] = float(key_assoc_val(pixel_count, min))
                if "unique" in stats:
                    feature_stats["unique"] = len(list(pixel_count.keys()))
                if "range" in stats:
                    try:
                        rmin = feature_stats["min"]
                    except KeyError:
                        rmin = float(masked.min())
                    try:
                        rmax = feature_stats["max"]
                    except KeyError:
                        rmax = float(masked.max())
                    feature_stats["range"] = rmax - rmin

                for pctile in [s for s in stats if s.startswith("percentile_")]:
                    q = get_percentile(pctile)
                    pctarr = masked.compressed()
                    feature_stats[pctile] = float(np.percentile(pctarr, q))

            if "nodata" in stats or "nan" in stats:
                featmasked = np.ma.MaskedArray(
                    fsrc.array, mask=(source_mask | ~rv_array)
                )

                if "nodata" in stats:
                    feature_stats["nodata"] = float(
                        np.ma.filled((featmasked == fsrc.nodata).sum(), 0)
                    )
                if "nan" in stats:
                    feature_stats["nan"] = (
                        float(np.ma.filled(np.isnan(featmasked).sum(), 0))
                        if has_nan
                        else 0
                    )

            if add_stats is not None:
                for stat_name, stat_func in add_stats.items():
                    n_params = len(inspect.signature(stat_func).parameters.keys())
                    if n_params == 3:
                        feature_stats[stat_name] = stat_func(
                            masked, feat["properties"], rv_array
                        )
                    # backwards compatible with two-argument function
                    elif n_params == 2:
                        feature_stats[stat_name] = stat_func(masked, feat["properties"])
                    # backwards compatible with single-argument function
                    else:
                        feature_stats[stat_name] = stat_func(masked)

            if raster_out:
                feature_stats["mini_raster_array"] = masked
                feature_stats["mini_raster_affine"] = fsrc.affine
                feature_stats["mini_raster_nodata"] = fsrc.nodata

            if prefix is not None:
                prefixed_feature_stats = {}
                for key, val in feature_stats.items():
                    newkey = f"{prefix}{key}"
                    prefixed_feature_stats[newkey] = val
                feature_stats = prefixed_feature_stats

            if geojson_out or properties_out:
                feature_stats = {**(feat.get("properties") or {}), **feature_stats}

            if geojson_out:
                # copy, the feature may belong to the caller
                feat = copy(feat)
                feat["properties"] = feature_stats
                yield feat
            else:
                yield feature_stats
