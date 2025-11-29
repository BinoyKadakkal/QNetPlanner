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


def run_viewshed_analysis(gateway_file, water_file, humidity_file, dem_file):
    """
    Computes viewshed for each gateway and identifies which sensors are visible.
    
    RETURNS:
        coverage_map = {
            gateway_id: {
                "water": [...],
                "humidity": [...]
            }
        }
    """

    logger.info("=== Viewshed Analysis Started ===")
    logger.info(f"Gateway file: {gateway_file}")
    logger.info(f"Water file: {water_file}")
    logger.info(f"Humidity file: {humidity_file}")
    logger.info(f"DEM file: {dem_file}")

    # ----------------------------------------
    # Load layers
    # ----------------------------------------
    gateways = QgsVectorLayer(gateway_file, "gateways", "ogr")
    water = QgsVectorLayer(water_file, "water_sensors", "ogr")
    humidity = QgsVectorLayer(humidity_file, "humidity_sensors", "ogr")
    dem = QgsRasterLayer(dem_file, "DEM")

    if not gateways.isValid():
        raise Exception("❌ Invalid gateway file")
    if not water.isValid():
        raise Exception("❌ Invalid water sensor file")
    if not humidity.isValid():
        raise Exception("❌ Invalid humidity sensor file")
    if not dem.isValid():
        raise Exception("❌ Invalid DEM raster")

    logger.info("All layers loaded successfully")

    # Ensure CRS match DEM
    target_crs = dem.crs()
    gateways = reproject_if_needed(gateways, target_crs)
    water = reproject_if_needed(water, target_crs)
    humidity = reproject_if_needed(humidity, target_crs)

    coverage_map = {}
    feedback = QgsProcessingFeedback()

    # ----------------------------------------
    # Process each gateway
    # ----------------------------------------
    for gw in gateways.getFeatures():

        gw_id = gw.id()
        geom = gw.geometry()

        if geom.type() != QgsWkbTypes.PointGeometry:
            logger.error(f"Gateway feature {gw_id} is not POINT")
            raise Exception("Gateway layer must contain POINT geometries")

        point = safe_point_from_geometry(geom)
        x = float(point.x())
        y = float(point.y())


        logger.info(f"Processing gateway {gw_id} at ({x}, {y})")

        # Height field check
        if "Height" in gw.fields().names():
            obs_height = gw["Height"]
        else:
            obs_height = 10  # default fallback
            logger.warning(f"Gateway {gw_id} missing 'Height'. Using default=10m")

        out_path = f"/tmp/viewshed_{gw_id}.tif"

        # ----------------------------------------
        # Run GDAL Viewshed
        # ----------------------------------------
        params = {
            'INPUT': dem_file,
            'BAND': 1,
            # ✅ OBSERVER as string "x,y" instead of QgsPointXY
            'OBSERVER': f"{x},{y}",
            'OBSERVER_HEIGHT': float(obs_height),
            'TARGET_HEIGHT': 1.0,
            'MAX_DISTANCE': 10000.0,        # adjust as needed
            'OUTPUT': out_path
        }

        try:
            logger.info(f"Running viewshed for gateway {gw_id}")
            processing.run("gdal:viewshed", params, feedback=feedback)
        except Exception as e:
            logger.error(f"❌ Viewshed failed for gateway {gw_id}: {str(e)}")
            raise

        # Load viewshed raster
        vs_raster = QgsRasterLayer(out_path, f"vs_{gw_id}")

        if not vs_raster.isValid():
            raise Exception("❌ Viewshed raster invalid — check GDAL installation")

        provider = vs_raster.dataProvider()   # ✅ get provider once

        # ----------------------------------------
        # Determine visible sensors
        # ----------------------------------------
        visible_water = []
        visible_humidity = []


        # Water sensor visibility
        for sensor in water.getFeatures():
            p = sensor.geometry().asPoint()
            val, ok = provider.sample(p, 1)   # ✅ correct sampling
            if ok and val == 255:             # 255 = visible in GDAL viewshed
                visible_water.append(sensor.id())

        # Humidity sensor visibility
        for sensor in humidity.getFeatures():
            p = sensor.geometry().asPoint()
            val, ok = provider.sample(p, 1)
            if ok and val == 255:
                visible_humidity.append(sensor.id())

        coverage_map[gw_id] = {
            "water": visible_water,
            "humidity": visible_humidity
        }

        logger.info(f"Gateway {gw_id} visible:")
        logger.info(f"  Water sensors: {visible_water}")
        logger.info(f"  Humidity sensors: {visible_humidity}")

    logger.info("=== Viewshed Analysis Completed Successfully ===")
    logger.info(f"Coverage Map:\n{pformat(coverage_map)}")

    return coverage_map

