from PyQt5 import uic
from PyQt5.QtWidgets import QDialog, QFileDialog
import os

FORM_CLASS, _ = uic.loadUiType(os.path.join(os.path.dirname(__file__), 'NetSense_dialog_base.ui'))

class NetSenseDialog(QDialog, FORM_CLASS):
    def __init__(self, parent=None):
        super(NetSenseDialog, self).__init__(parent)
        self.setupUi(self)
        self.gateway_path = None
        self.water_path = None
        self.humidity_path = None
        self.dem_path = None

        self.btnBrowseGateway.clicked.connect(lambda: self.select_file("gateway"))
        self.btnBrowseWater.clicked.connect(lambda: self.select_file("water"))
        self.btnBrowseHumidity.clicked.connect(lambda: self.select_file("humidity"))
        self.btnBrowseDEM.clicked.connect(lambda: self.select_file("dem"))

    def select_file(self, file_type):
        path, _ = QFileDialog.getOpenFileName(self, "Select File", "", "All Files (*)")
        if not path:
            return
        if file_type == "gateway":
            self.gateway_path = path
            self.txtGateway.setText(path)
        elif file_type == "water":
            self.water_path = path
            self.txtWater.setText(path)
        elif file_type == "humidity":
            self.humidity_path = path
            self.txtHumidity.setText(path)
        elif file_type == "dem":
            self.dem_path = path
            self.txtDEM.setText(path)
