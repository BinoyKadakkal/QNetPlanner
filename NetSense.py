import os
from qgis.PyQt.QtWidgets import QAction, QFileDialog, QMessageBox, QProgressBar
from qgis.PyQt.QtGui import QIcon
from .NetSense_dialog import NetSenseDialog
from .processing_utils import run_viewshed_analysis
from .optimization import optimize_gateways_and_sensors
from .logger import logger
from qgis.PyQt.QtCore import Qt
from qgis.core import Qgis


class NetSense:
    def __init__(self, iface):
        logger.info("Initializing NetSense plugin")
        self.iface = iface
        self.plugin_dir = os.path.dirname(__file__)
        self.dlg = NetSenseDialog()
        self.action = None

    def initGui(self):
        logger.info("Adding NetSense plugin to QGIS GUI")
        icon_path = os.path.join(self.plugin_dir, 'icon.png')

        if not os.path.exists(icon_path):
            logger.warning(f"Icon file not found at {icon_path}")

        self.action = QAction(QIcon(icon_path), "NetSense", self.iface.mainWindow())
        self.action.triggered.connect(self.run)

        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu("&NetSense", self.action)

        logger.info("NetSense plugin successfully added to GUI")

    def unload(self):
        logger.info("Unloading NetSense plugin")
        self.iface.removeToolBarIcon(self.action)
        self.iface.removePluginMenu("&NetSense", self.action)
        logger.info("NetSense plugin unloaded")

    
    def run(self):
        logger.info("NetSense plugin run started")

        if not self.dlg.exec_():
            logger.info("User canceled the dialog, exiting plugin")
            return

        gateway_file = self.dlg.gatewayPath.text()
        water_file = self.dlg.waterPath.text()
        humidity_file = self.dlg.humidityPath.text()
        dem_file = self.dlg.demPath.text()

        # NEW: read desired sensor counts from UI
        water_to_select = self.dlg.waterCountSpin.value()
        humidity_to_select = self.dlg.humidityCountSpin.value()

        logger.info(f"Gateway: {gateway_file}, Water: {water_file}, Humidity: {humidity_file}, DEM: {dem_file}")
        logger.info(f"Requested selection: water_to_select={water_to_select}, "f"humidity_to_select={humidity_to_select}")
        if not (gateway_file and water_file and humidity_file and dem_file):
            logger.warning("Missing one or more input files. Aborting.")
            QMessageBox.warning(None, "Missing Input", "Please select all input files.")
            return

        # ✅ STEP 2 (OPTIONAL): Create a live progress bar
        progress_message_bar = self.iface.messageBar().createMessage("NetSense", "Running analysis...")
        progress = QProgressBar()
        progress.setMaximum(0)  # "indeterminate" - spinning animation
        progress.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        progress_message_bar.layout().addWidget(progress)
        self.iface.messageBar().pushWidget(progress_message_bar, Qgis.Info)

        logger.info("Progress bar displayed - analysis started")

        try:
            logger.info("Starting viewshed analysis...")
            coverage_map = run_viewshed_analysis(gateway_file, water_file, humidity_file, dem_file)
            logger.info("Viewshed analysis completed.")
            self.iface.messageBar().pushMessage("NetSense", "Viewshed analysis completed.", level=Qgis.Success, duration=4)
        except Exception as e:
            self.iface.messageBar().clearWidgets()  # remove progress bar
            logger.error(f"Viewshed analysis failed: {str(e)}", exc_info=True)
            QMessageBox.critical(None, "Error", f"Viewshed Analysis Failed:\n{str(e)}")
            return

        try:
            logger.info("Starting optimization process...")
            # Treat 0 as "no exact requirement" → use >=1 fallback
            water_arg = water_to_select if water_to_select > 0 else None
            humidity_arg = humidity_to_select if humidity_to_select > 0 else None

            gateways, sensors = optimize_gateways_and_sensors(
                coverage_map,
                water_to_select=water_arg,
                humidity_to_select=humidity_arg)
            logger.info(f"Optimization completed. Selected gateways: {gateways}, sensors: {sensors}")
            self.iface.messageBar().pushMessage("NetSense", "Optimization completed successfully.", level=Qgis.Success, duration=5)
        except Exception as e:
            self.iface.messageBar().clearWidgets()  # remove progress bar
            logger.error(f"Optimization failed: {str(e)}", exc_info=True)
            QMessageBox.critical(None, "Error", f"Optimization Failed:\n{str(e)}")
            return

        # ✅ Remove progress bar when done
        self.iface.messageBar().clearWidgets()
        self.iface.messageBar().pushMessage("NetSense", "✅ NetSense process completed successfully!", level=Qgis.Success, duration=6)

        QMessageBox.information(
            None, "NetSense Result",
            f"Optimal Gateways:\n{gateways}\n\nOptimal Sensors:\n{sensors}"
        )

        logger.info("✅ NetSense run completed successfully.")
