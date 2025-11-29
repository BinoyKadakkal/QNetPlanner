from qgis.PyQt.QtWidgets import QAction, QFileDialog, QMessageBox
from qgis.core import *
from qgis.utils import iface
import os
from .NetSense_dialog import NetSenseDialog
from pulp import LpProblem, LpVariable, LpMinimize, lpSum, LpBinary, PULP_CBC_CMD
from osgeo import gdal
from PyQt5.QtCore import QVariant

class NetSense:
    def __init__(self, iface):
        self.iface = iface
        self.plugin_dir = os.path.dirname(__file__)
        self.action = None
        self.dlg = None

    def initGui(self):
        self.action = QAction("NetSense", self.iface.mainWindow())
        self.action.triggered.connect(self.run)
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu("&NetSense", self.action)

    def unload(self):
        self.iface.removeToolBarIcon(self.action)
        self.iface.removePluginMenu("&NetSense", self.action)

    def run(self):
        if not self.dlg:
            self.dlg = NetSenseDialog()

        self.dlg.show()
        self.dlg.exec_()

        gateway_path = self.dlg.gateway_path
        water_path = self.dlg.water_path
        humidity_path = self.dlg.humidity_path
        dem_path = self.dlg.dem_path

        if not all([gateway_path, water_path, humidity_path, dem_path]):
            QMessageBox.warning(None, "Missing input", "Please select all required input files.")
            return

        self.run_optimization(gateway_path, water_path, humidity_path, dem_path)

    def run_optimization(self, gateway_path, water_path, humidity_path, dem_path):
        gateway_layer = QgsVectorLayer(gateway_path, "Gateways", "ogr")
        water_layer = QgsVectorLayer(water_path, "Water Sensors", "ogr")
        humidity_layer = QgsVectorLayer(humidity_path, "Humidity Sensors", "ogr")

        if not gateway_layer.isValid() or not water_layer.isValid() or not humidity_layer.isValid():
            QMessageBox.critical(None, "Error", "Failed to load one or more input layers.")
            return

        dem_ds = gdal.Open(dem_path)
        if dem_ds is None:
            QMessageBox.critical(None, "Error", "Could not open DEM file.")
            return

        # --- Extract point coordinates ---
        gateways = []
        for f in gateway_layer.getFeatures():
            attrs = f.attributes()
            field_names = [f.name() for f in gateway_layer.fields()]
            height = f["Height"] if "Height" in field_names else 10  # default height = 10 m
            gateways.append((f.geometry().asPoint(), height))
        water_sensors = [f.geometry().asPoint() for f in water_layer.getFeatures()]
        humidity_sensors = [f.geometry().asPoint() for f in humidity_layer.getFeatures()]

        num_gateways = len(gateways)
        num_water = len(water_sensors)
        num_humidity = len(humidity_sensors)

        gateway_costs = [1]*num_gateways
        water_costs = [1]*num_water
        humidity_costs = [1]*num_humidity

        # --- Compute coverage map ---
        coverage_map = {g: {"Water": [], "Humidity": []} for g in range(num_gateways)}
        for g_idx, (gw_point, height) in enumerate(gateways):
            for w_idx, wpt in enumerate(water_sensors):
                if gw_point.distance(wpt) < 1000:
                    coverage_map[g_idx]["Water"].append(w_idx)
            for h_idx, hpt in enumerate(humidity_sensors):
                if gw_point.distance(hpt) < 1000:
                    coverage_map[g_idx]["Humidity"].append(h_idx)

        # --- Run ILP optimization ---
        model = LpProblem("NetSenseOptimization", LpMinimize)
        x = [LpVariable(f"x_{i}", cat=LpBinary) for i in range(num_gateways)]
        w = [LpVariable(f"w_{i}", cat=LpBinary) for i in range(num_water)]
        h = [LpVariable(f"h_{i}", cat=LpBinary) for i in range(num_humidity)]

        model += (
            lpSum([gateway_costs[i]*x[i] for i in range(num_gateways)]) +
            lpSum([water_costs[i]*w[i] for i in range(num_water)]) +
            lpSum([humidity_costs[i]*h[i] for i in range(num_humidity)])
        ), "TotalCost"

        for i in range(num_water):
            gateways_covering = [g for g in range(num_gateways) if i in coverage_map[g]["Water"]]
            model += w[i] <= lpSum([x[g] for g in gateways_covering]) if gateways_covering else w[i] == 0

        for i in range(num_humidity):
            gateways_covering = [g for g in range(num_gateways) if i in coverage_map[g]["Humidity"]]
            model += h[i] <= lpSum([x[g] for g in gateways_covering]) if gateways_covering else h[i] == 0

        model.solve(PULP_CBC_CMD(msg=False))

        selected_gateways = [i for i in range(num_gateways) if x[i].value() == 1]
        selected_water = [i for i in range(num_water) if w[i].value() == 1]
        selected_humidity = [i for i in range(num_humidity) if h[i].value() == 1]

        # --- Create and add output layer ---
        mem_layer = QgsVectorLayer("Point?crs=EPSG:4326", "Optimized_Gateways", "memory")
        prov = mem_layer.dataProvider()
        prov.addAttributes([QgsField("selected", QVariant.Int)])
        mem_layer.updateFields()

        for i in selected_gateways:
            f = QgsFeature()
            f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(gateways[i][0])))
            f.setAttributes([1])
            prov.addFeature(f)

        QgsProject.instance().addMapLayer(mem_layer)

        QMessageBox.information(None, "Optimization Complete",
                                f"Selected Gateways: {len(selected_gateways)}\n"
                                f"Selected Water Sensors: {len(selected_water)}\n"
                                f"Selected Humidity Sensors: {len(selected_humidity)}")
