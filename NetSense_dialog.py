# NetSense_dialog.py
import os
from qgis.PyQt import uic
from qgis.PyQt.QtWidgets import (
    QDialog, QFileDialog, QTableWidgetItem, QLineEdit,
    QPushButton, QSpinBox, QWidget
)
from qgis.PyQt.QtCore import Qt
from qgis.core import QgsVectorLayer
from .logger import logger

FORM_CLASS, _ = uic.loadUiType(os.path.join(os.path.dirname(__file__), "NetSense_dialog_base.ui"))


class NetSenseDialog(QDialog, FORM_CLASS):
    def __init__(self, parent=None):
        super(NetSenseDialog, self).__init__(parent)
        self.setupUi(self)

        # internal sensor config: stype -> {"files": [paths], "count": int}
        self.sensor_config = {}

        logger.info("NetSenseDialog initialized")

        # Connect main buttons
        try:
            self.gatewayBrowse.clicked.connect(self.selectGateway)
        except Exception:
            logger.debug("gatewayBrowse widget not found in UI")

        try:
            self.demBrowse.clicked.connect(self.selectDEM)
        except Exception:
            logger.debug("demBrowse widget not found in UI")

        # Add sensor type button
        try:
            self.addSensorTypeBtn.clicked.connect(self.add_sensor_type_row)
        except Exception:
            logger.warning("addSensorTypeBtn not found in UI")

        # Show log button
        try:
            self.showLogButton.clicked.connect(self.show_log_window)
        except Exception:
            logger.debug("showLogButton not present in UI")

        # Connect dialog button box OK/Cancel
        try:
            self.buttonBox.accepted.connect(self.accept)
            self.buttonBox.rejected.connect(self.reject)
        except Exception:
            logger.debug("buttonBox not present or missing signals")

    def selectGateway(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select Gateway File", "", "GeoJSON (*.geojson);;Shapefile (*.shp);;All files (*)")
        if path:
            try:
                self.gatewayPath.setText(path)
            except Exception:
                logger.warning("gatewayPath widget missing; selected: %s", path)
            logger.info("Gateway file selected: %s", path)

    def selectDEM(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select DEM (GeoTIFF)", "", "GeoTIFF (*.tif *.tiff);;All files (*)")
        if path:
            try:
                self.demPath.setText(path)
            except Exception:
                logger.warning("demPath widget missing; selected: %s", path)
            logger.info("DEM file selected: %s", path)

    def add_sensor_type_row(self, stype_default: str = None, files: list = None, count: int = 1):
        files = files or []
        row = self.sensorTable.rowCount()
        self.sensorTable.insertRow(row)

        # 0: Sensor Type
        type_item = QTableWidgetItem(stype_default or f"sensor_{row+1}")
        type_item.setFlags(type_item.flags() | Qt.ItemIsEditable)
        self.sensorTable.setItem(row, 0, type_item)

        # 1: Files
        files_edit = QLineEdit(";".join(files))
        files_edit.setReadOnly(True)
        self.sensorTable.setCellWidget(row, 1, files_edit)

        # 2: Browse button
        btn_browse = QPushButton("Browse")
        btn_browse.clicked.connect(lambda _, r=row: self._browse_files_for_row(r))
        self.sensorTable.setCellWidget(row, 2, btn_browse)

        # 3: Select Count (initially only min=1)
        spin = QSpinBox()
        spin.setMinimum(1)
        spin.setValue(1)
        spin.valueChanged.connect(lambda val, r=row: self._on_count_changed(r, val))
        self.sensorTable.setCellWidget(row, 3, spin)

        # 4: Remove
        btn_remove = QPushButton("Remove")
        btn_remove.clicked.connect(lambda _, r=row: self._remove_row(r))
        self.sensorTable.setCellWidget(row, 4, btn_remove)

        # init config
        stype = type_item.text()
        self.sensor_config[stype] = {
            "files": [],
            "count": 1,
            "feature_count": 0
        }

        logger.info("Added sensor row: %s", stype)

    def _browse_files_for_row(self, row):
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Sensor Files",
            "",
            "Vector files (*.shp *.geojson *.gpkg)"
        )
        if not files:
            return

        # Update UI
        files_edit = self.sensorTable.cellWidget(row, 1)
        files_edit.setText(";".join(files))

        stype = self.sensorTable.item(row, 0).text()

        # Count total features
        feature_count = 0
        for f in files:
            vl = QgsVectorLayer(f, "", "ogr")
            if vl.isValid():
                feature_count += vl.featureCount()

        # Update config
        self.sensor_config[stype]["files"] = list(files)
        self.sensor_config[stype]["feature_count"] = feature_count

        # Update spinbox limits
        spin = self.sensorTable.cellWidget(row, 3)
        spin.blockSignals(True)
        spin.setMinimum(1)
        spin.setMaximum(max(1, feature_count))
        spin.setValue(min(spin.value(), feature_count))
        spin.blockSignals(False)

        logger.info(
            "Sensor %s loaded: %d features",
            stype, feature_count
        )




    def _on_count_changed(self, row, val):
        stype = self.sensorTable.item(row, 0).text() if self.sensorTable.item(row, 0) else None
        if not stype:
            return
        self._ensure_config_key_for_row(row, stype)
        self.sensor_config[stype]["count"] = int(val)
        logger.debug("Row %d (%s) count -> %d", row, stype, val)

    def _remove_row(self, row):
        stype = self.sensorTable.item(row, 0).text() if self.sensorTable.item(row, 0) else None
        if stype and stype in self.sensor_config:
            del self.sensor_config[stype]
            logger.info("Removed sensor config for type: %s", stype)
        self.sensorTable.removeRow(row)
        self._resync_table_callbacks()

    def _resync_table_callbacks(self):
        for r in range(self.sensorTable.rowCount()):
            btn = self.sensorTable.cellWidget(r, 2)
            if isinstance(btn, QPushButton):
                try:
                    btn.clicked.disconnect()
                except Exception:
                    pass
                btn.clicked.connect(lambda _, rr=r: self._browse_files_for_row(rr))
            btnr = self.sensorTable.cellWidget(r, 4)
            if isinstance(btnr, QPushButton):
                try:
                    btnr.clicked.disconnect()
                except Exception:
                    pass
                btnr.clicked.connect(lambda _, rr=r: self._remove_row(rr))
            spin = self.sensorTable.cellWidget(r, 3)
            if hasattr(spin, "valueChanged"):
                try:
                    spin.valueChanged.disconnect()
                except Exception:
                    pass
                spin.valueChanged.connect(lambda val, rr=r: self._on_count_changed(rr, val))
        self._sync_config_keys_from_table()

    def _ensure_config_key_for_row(self, row, stype):
        if stype not in self.sensor_config:
            self.sensor_config[stype] = {"files": [], "count": 0}

    def _sync_config_keys_from_table(self):
        new_cfg = {}
        for r in range(self.sensorTable.rowCount()):
            stype = self.sensorTable.item(r, 0).text() if self.sensorTable.item(r, 0) else f"sensor_{r+1}"
            files_widget = self.sensorTable.cellWidget(r, 1)
            files = []
            if isinstance(files_widget, QLineEdit):
                txt = files_widget.text().strip()
                if txt:
                    files = txt.split(";")
            spin = self.sensorTable.cellWidget(r, 3)
            count = int(spin.value()) if hasattr(spin, "value") else 0
            prev = self.sensor_config.get(stype, {})
            files = files or prev.get("files", [])
            count = count or prev.get("count", 0)
            new_cfg[stype] = {"files": list(files), "count": int(count)}
        self.sensor_config = new_cfg
        logger.debug("sensor_config synchronized with table: %s", self.sensor_config)

    def get_sensor_files_dict_and_counts(self):
        self._sync_config_keys_from_table()
        sensor_files = {}
        select_counts = {}
        for stype, info in self.sensor_config.items():
            files = info.get("files", []) or []
            cnt = info.get("count", 0)
            sensor_files[stype] = files
            select_counts[stype] = int(cnt) if cnt and int(cnt) > 0 else None
        return sensor_files, select_counts

    def show_log_window(self):
        try:
            logpath = os.path.join(os.path.dirname(__file__), "netsense.log")
            if os.path.exists(logpath):
                with open(logpath, "r") as fh:
                    tail = fh.read()[-8192:]
                from qgis.PyQt.QtWidgets import QDialog, QTextEdit, QVBoxLayout
                dlg = QDialog(self)
                dlg.setWindowTitle("NetSense Log")
                te = QTextEdit()
                te.setReadOnly(True)
                te.setPlainText(tail)
                v = QVBoxLayout()
                v.addWidget(te)
                dlg.setLayout(v)
                dlg.resize(800, 400)
                dlg.exec_()
            else:
                from qgis.PyQt.QtWidgets import QMessageBox
                QMessageBox.information(self, "Log not found", f"Log file not found: {logpath}")
        except Exception as ex:
            logger.exception("Failed to open log window: %s", ex)
