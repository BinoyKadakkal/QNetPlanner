import os
from qgis.PyQt import uic
from qgis.PyQt.QtWidgets import QDialog, QFileDialog
from .logger import logger
from PyQt5.QtWidgets import QMessageBox


FORM_CLASS, _ = uic.loadUiType(os.path.join(os.path.dirname(__file__), 'NetSense_dialog_base.ui'))

class NetSenseDialog(QDialog, FORM_CLASS):

    def __init__(self, parent=None):
        super(NetSenseDialog, self).__init__(parent)
        self.setupUi(self)

        logger.info("NetSenseDialog initialized")
        logger.debug("UI setup completed and buttons ready to connect")

        # ★ FIX: Connect OK and Cancel buttons
        self.buttonBox.accepted.connect(self.accept)
        self.buttonBox.rejected.connect(self.reject)
        # Connect button signals
        self.gatewayBrowse.clicked.connect(self.selectGateway)
        self.waterBrowse.clicked.connect(self.selectWater)
        self.humidityBrowse.clicked.connect(self.selectHumidity)
        self.demBrowse.clicked.connect(self.selectDEM)
        self.showLogButton.clicked.connect(self.show_log_window)


        logger.debug("Button signal connections established")


    # --------------------
    # Select gateway file
    # --------------------
    def selectGateway(self):
        logger.info("Gateway file selection started")
        file, _ = QFileDialog.getOpenFileName(
            self,
            "Select Gateway Locations File",
            "",
            "GeoJSON (*.geojson);;Shapefile (*.shp)"
        )
        if file:
            logger.info(f"Gateway file selected: {file}")
            self.gatewayPath.setText(file)
        else:
            logger.warning("Gateway file selection cancelled")


    # --------------------
    # Select water sensor file
    # --------------------
    def selectWater(self):
        logger.info("Water sensor file selection started")
        file, _ = QFileDialog.getOpenFileName(
            self,
            "Select Water Sensor Locations File",
            "",
            "GeoJSON (*.geojson);;Shapefile (*.shp)"
        )
        if file:
            logger.info(f"Water sensor file selected: {file}")
            self.waterPath.setText(file)
        else:
            logger.warning("Water sensor file selection cancelled")


    # --------------------
    # Select humidity sensor file
    # --------------------
    def selectHumidity(self):
        logger.info("Humidity sensor file selection started")
        file, _ = QFileDialog.getOpenFileName(
            self,
            "Select Humidity Sensor Locations File",
            "",
            "GeoJSON (*.geojson);;Shapefile (*.shp)"
        )
        if file:
            logger.info(f"Humidity sensor file selected: {file}")
            self.humidityPath.setText(file)
        else:
            logger.warning("Humidity sensor file selection cancelled")


    # --------------------
    # Select DEM file
    # --------------------
    def selectDEM(self):
        logger.info("DEM file selection started")
        file, _ = QFileDialog.getOpenFileName(
            self,
            "Select DEM Raster",
            "",
            "GeoTIFF (*.tif)"
        )
        if file:
            logger.info(f"DEM file selected: {file}")
            self.demPath.setText(file)
        else:
            logger.warning("DEM file selection cancelled")

    def show_log_window(self):
        log_path = os.path.join(os.path.dirname(__file__), "netsense.log")

        if not os.path.exists(log_path):
            QMessageBox.warning(self, "Log Error", "Log file not found!")
            return

        try:
            with open(log_path, "r") as f:
                log_content = f.read()
        except Exception as e:
            QMessageBox.critical(self, "Error", str(e))
            return

        # show in a simple message box
        msg = QMessageBox(self)
        msg.setWindowTitle("NetSense Log")
        msg.setText(log_content if log_content else "Log is empty.")
        msg.exec_()
