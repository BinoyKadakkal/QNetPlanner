import os
from qgis.core import (
    QgsRasterLayer,
    QgsVectorLayer,
    QgsProcessingFeedback,
    QgsProcessingFeatureSourceDefinition,
    QgsRaster,
    QgsCoordinateTransform,
    QgsProject,
    QgsWkbTypes
)
from qgis.PyQt.QtCore import QVariant
import processing
from .logger import logger
from pprint import pformat



def reproject_if_needed(layer, target_crs):
    """Reprojects a vector layer to match target CRS."""
    if layer.crs() == target_crs:
        return layer

    logger.warning("CRS mismatch detected — reprojecting layer")

    result = processing.run(
        "native:reprojectlayer",
        {
            "INPUT": layer,
            "TARGET_CRS": target_crs,
            "OUTPUT": "memory:"
        }
    )
    return result["OUTPUT"]


def safe_point_from_geometry(geom):
    """Extract a point safely even if geometry is multipoint or has Z/M."""
    if geom.type() == QgsWkbTypes.PointGeometry:
        return geom.asPoint()
    else:
        # fallback: take centroid for polygons/multipoints
        return geom.centroid().asPoint()


def run_viewshed_analysis(gateway_file, sensor_files_dict, dem_file, max_distance=5000.0):
    """
    Compute viewsheds for each gateway and determine which sensors (from arbitrary sensor types)
    are visible by each gateway.

    Inputs:
        gateway_file: path to gateway vector (POINTs) (one file)
        sensor_files_dict: dict { sensor_type: [file1, file2, ...], ... }
        dem_file: path to DEM raster
        max_distance: maximum viewshed distance (map units)

    Returns:
        coverage_map: { gw_id: { sensor_type: [global_sensor_id, ...], ... }, ... }
        reverse_sensor_map: { global_sensor_id: (sensor_type, original_feature_id) }
        gateway_positions: { gw_id: (x,y) }
        sensor_positions: { global_sensor_id: (x,y) }
        viewshed_paths: { gw_id: "/tmp/viewshed_<gw_id>.tif" }
    """
    import os
    import processing
    from qgis.core import (
        QgsVectorLayer, QgsRasterLayer, QgsProcessingFeedback,
        QgsWkbTypes
    )
    from .logger import logger

    logger.info("=== Viewshed Analysis Started ===")
    logger.info(f"Gateway file: {gateway_file}")
    logger.info(f"DEM file: {dem_file}")
    logger.info(f"Sensor types: {list(sensor_files_dict.keys())}")

    # ---------------------
    # Load gateway & DEM
    # ---------------------
    gateways = QgsVectorLayer(gateway_file, "gateways", "ogr")
    dem = QgsRasterLayer(dem_file, "DEM")

    if not gateways.isValid():
        raise Exception("Invalid gateway file")
    if not dem.isValid():
        raise Exception("Invalid DEM raster")

    logger.info("Gateways and DEM loaded successfully")

    # ---------------------
    # Helpers (local)
    # ---------------------
    def reproject_if_needed(layer, target_crs):
        """Reproject a layer to target_crs and return the reprojected layer (memory)."""
        if layer.crs() == target_crs:
            return layer
        res = processing.run(
            "native:reprojectlayer",
            {"INPUT": layer, "TARGET_CRS": target_crs, "OUTPUT": "memory:"}
        )
        return res["OUTPUT"]

    def safe_point_from_geometry(geom):
        """Return a point (QgsPointXY / QgsPoint) that represents the feature location:
           - If POINT geometry, return that point
           - Else, return centroid point
        """
        if geom is None:
            return None
        if geom.type() == QgsWkbTypes.PointGeometry:
            return geom.asPoint()
        return geom.centroid().asPoint()

    # ---------------------
    # Build sensors_by_type : sensor_type -> list of (QgsPoint, orig_feature_id)
    # ---------------------
    target_crs = dem.crs()
    sensors_by_type = {}

    for stype, file_list in sensor_files_dict.items():
        sensors_by_type[stype] = []
        files = file_list or []
        for path in files:
            if not path:
                continue
            layer = QgsVectorLayer(path, os.path.basename(path), "ogr")
            if not layer.isValid():
                logger.warning(f"Skipping invalid sensor file for type '{stype}': {path}")
                continue
            # reproject sensor layer to DEM CRS if needed
            if layer.crs() != target_crs:
                layer = reproject_if_needed(layer, target_crs)
            for feat in layer.getFeatures():
                geom = feat.geometry()
                if geom is None:
                    continue
                pt = safe_point_from_geometry(geom)
                if pt is None:
                    continue
                sensors_by_type[stype].append((pt, feat.id()))

    # ---------------------
    # Assign global integer IDs to all sensors across all types
    # ---------------------
    sensor_global_map = {}   # (stype, orig_id) -> global_id
    reverse_sensor_map = {}  # global_id -> (stype, orig_id)
    sensor_positions = {}    # global_id -> (x,y)
    next_sensor_id = 0

    for stype, pts in sensors_by_type.items():
        for pt, orig_id in pts:
            key = (stype, str(orig_id))
            sensor_global_map[key] = next_sensor_id
            reverse_sensor_map[next_sensor_id] = key
            sensor_positions[next_sensor_id] = (float(pt.x()), float(pt.y()))
            next_sensor_id += 1

    logger.info(f"Assigned {next_sensor_id} global sensor IDs (across {len(sensors_by_type)} types)")

    # ---------------------
    # Prepare outputs and processing feedback
    # ---------------------
    coverage_map = {}       # gw_id -> { stype: [global_ids,...], ... }
    gateway_positions = {}  # gw_id -> (x,y)
    viewshed_paths = {}     # gw_id -> path

    feedback = QgsProcessingFeedback()

    # ---------------------
    # Loop gateways: run viewshed, sample visible sensors
    # ---------------------
    for gw in gateways.getFeatures():
        gw_id = gw.id()
        geom = gw.geometry()
        if geom is None:
            logger.warning(f"Gateway {gw_id} has no geometry; skipping")
            continue
        if geom.type() != QgsWkbTypes.PointGeometry:
            logger.error(f"Gateway feature {gw_id} is not POINT geometry")
            raise Exception("Gateway layer must contain POINT geometries")

        point = safe_point_from_geometry(geom)
        if point is None:
            logger.warning(f"Gateway {gw_id} geometry produced no point; skipping")
            continue

        x = float(point.x())
        y = float(point.y())
        gateway_positions[gw_id] = (x, y)

        # observer height: field "Height" if present
        obs_height = 10.0
        try:
            if "Height" in gw.fields().names():
                val = gw["Height"]
                # guard for None or empty
                obs_height = float(val) if val is not None else 10.0
        except Exception:
            obs_height = 10.0

        logger.info(f"Processing gateway {gw_id} at ({x}, {y}) with observer height {obs_height}")

        out_path = f"/tmp/viewshed_{gw_id}.tif"
        viewshed_paths[gw_id] = out_path

        params = {
            'INPUT': dem_file,
            'BAND': 1,
            # using OBSERVER_X / OBSERVER_Y parameters (works on many QGIS versions)
            'OBSERVER': f"{x},{y}",
            'OBSERVER_HEIGHT': float(obs_height),
            'TARGET_HEIGHT': 1.0,
            'MAX_DISTANCE': float(max_distance),
            'OUTPUT': out_path
        }

        try:
            processing.run("gdal:viewshed", params, feedback=feedback)
        except Exception as e:
            logger.error(f"Viewshed failed for gateway {gw_id}: {e}")
            raise

        # load viewshed raster and provider
        vs_raster = QgsRasterLayer(out_path, f"vs_{gw_id}")
        if not vs_raster.isValid():
            raise Exception(f"Viewshed raster invalid for gateway {gw_id}")
        provider = vs_raster.dataProvider()

        # prepare per-type visible lists for this gateway
        gw_visible = {stype: [] for stype in sensors_by_type.keys()}

        # sample each sensor point from that viewshed raster
        for stype, pts in sensors_by_type.items():
            for pt, orig_id in pts:
                # provider.sample returns (value, success_flag) in many QGIS versions
                try:
                    value, ok = provider.sample(pt, 1)
                except Exception:
                    # fallback: some environments might return (ok, value)
                    try:
                        ok, value = provider.sample(pt, 1)
                    except Exception:
                        # cannot sample - treat as not visible
                        logger.debug(f"Sampling failure for sensor {orig_id} (type {stype}) at gateway {gw_id}")
                        continue

                # treat any non-zero visible value (covers 1 or 255 conventions)
                if ok and value is not None:
                    try:
                        valf = float(value)
                    except Exception:
                        valf = 0.0
                    if valf != 0.0:
                        global_id = sensor_global_map.get((stype, str(orig_id)))
                        if global_id is not None:
                            gw_visible[stype].append(global_id)

        coverage_map[gw_id] = gw_visible

        # logging summary for this gateway
        for stype, lst in gw_visible.items():
            logger.info(f"Gateway {gw_id} visible {stype}: {lst}")

    logger.info("=== Viewshed Analysis Completed ===")
    return coverage_map, reverse_sensor_map, gateway_positions, sensor_positions, viewshed_paths

