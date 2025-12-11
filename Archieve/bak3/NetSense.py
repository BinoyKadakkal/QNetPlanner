# NetSense.py
import os
import traceback
from qgis.PyQt.QtWidgets import QAction, QMessageBox
from qgis.PyQt.QtGui import QIcon

from .NetSense_dialog import NetSenseDialog
from .processing_utils import run_viewshed_analysis, reproject_if_needed
from .costs import compute_all_costs_pipeline
from .optimization import generalized_optimizer
from .logger import logger


class NetSense:
    """
    Main plugin class for NetSense.
    """

    def __init__(self, iface):
        """
        iface: QGIS interface instance injected by QGIS when plugin loads.
        """
        self.iface = iface
        self.plugin_dir = os.path.dirname(__file__)
        self.dlg = NetSenseDialog()
        self.action = None
        logger.info("Initializing NetSense plugin")

    def initGui(self):
        """
        Called by QGIS to create menu/toolbar entries.
        """
        try:
            icon_path = os.path.join(self.plugin_dir, "icon.png")
            if not os.path.exists(icon_path):
                logger.warning("Icon file not found at %s", icon_path)
            self.action = QAction(QIcon(icon_path), "NetSense", self.iface.mainWindow())
            self.action.triggered.connect(self.run)
            self.iface.addToolBarIcon(self.action)
            self.iface.addPluginToMenu("&NetSense", self.action)
            logger.info("Added NetSense to QGIS GUI")
        except Exception:
            logger.exception("Failed to initialize GUI")

    def unload(self):
        """
        Remove menu/toolbar items when plugin unloaded.
        """
        try:
            if self.action:
                self.iface.removeToolBarIcon(self.action)
                self.iface.removePluginMenu("&NetSense", self.action)
            logger.info("NetSense plugin unloaded")
        except Exception:
            logger.exception("Error unloading NetSense plugin")

    def run(self):
        """
        Called when the user clicks the plugin action.
        Shows dialog, runs viewshed -> cost -> optimization pipeline and reports results.
        """
        logger.info("NetSense plugin run started")
        try:
            # Show dialog; if user cancels, exit quietly
            ok = self.dlg.exec_()
            if not ok:
                logger.info("User canceled the dialog, exiting plugin")
                return

            # Gather inputs from dialog
            gateway_file = None
            dem_file = None
            try:
                gateway_file = self.dlg.gatewayPath.text().strip()
            except Exception:
                logger.debug("gatewayPath not available in UI")
            try:
                dem_file = self.dlg.demPath.text().strip()
            except Exception:
                logger.debug("demPath not available in UI")

            sensor_files_dict, select_counts = self.dlg.get_sensor_files_dict_and_counts()
            logger.info("Dialog inputs: gateway=%s dem=%s sensor_types=%s", gateway_file, dem_file, list(sensor_files_dict.keys()))

            # Validate essential inputs
            if not gateway_file:
                QMessageBox.warning(None, "Missing input", "Please select a gateway file.")
                logger.warning("Missing gateway file")
                return
            if not dem_file:
                QMessageBox.warning(None, "Missing input", "Please select a DEM raster file.")
                logger.warning("Missing DEM file")
                return
            if not sensor_files_dict or all(len(v) == 0 for v in sensor_files_dict.values()):
                QMessageBox.warning(None, "Missing input", "Please add at least one sensor type and attach file(s).")
                logger.warning("No sensor files provided")
                return

            # Run viewshed analysis
            logger.info("Starting viewshed analysis...")
            try:
                (
                    coverage_map,
                    reverse_sensor_map,
                    gateway_positions,
                    sensor_positions,
                    viewshed_paths,
                    gateway_attr_costs,
                    sensor_attr_costs
                ) = run_viewshed_analysis(gateway_file, sensor_files_dict, dem_file)
            except Exception as e:
                logger.exception("Viewshed Analysis Failed: %s", e)
                QMessageBox.critical(None, "Viewshed Analysis Failed", f"Viewshed analysis failed:\n{e}")
                return

            logger.info("Viewshed analysis completed.")
            logger.debug("Coverage map: %s", coverage_map)

            # Compute costs (gateway and sensors) using costs pipeline
            try:
                costs_out = compute_all_costs_pipeline(
                    dem_path=dem_file,
                    gateway_positions=gateway_positions,
                    sensor_positions=sensor_positions,
                    viewshed_paths=viewshed_paths,
                    coverage_map=coverage_map,
                    gateway_attr_costs=gateway_attr_costs,
                    sensor_attr_costs=sensor_attr_costs,
                    gateway_weights=None,
                    sensor_weights=None,
                    gateway_selection_for_sensor_distances=list(gateway_positions.keys()),
                    reverse_sensor_map=reverse_sensor_map
                )
            except Exception as e:
                logger.exception("Cost computation failed: %s", e)
                QMessageBox.critical(None, "Cost Computation Failed", f"Cost computation failed:\n{e}")
                return

            gateway_costs = costs_out.get("gateway_costs", {})
            sensor_costs_flat = costs_out.get("sensor_costs", {})

            logger.info("Costs computed. Gateways: %s", gateway_costs.keys())
            logger.debug("Sensor flat costs sample: %s", dict(list(sensor_costs_flat.items())[:10]))

            # Reshape sensor costs into per-type mapping required by optimizer
            sensor_costs_by_type = {}
            for gid, cost in sensor_costs_flat.items():
                stype, orig_fid = reverse_sensor_map.get(gid, (None, None))
                if stype is None:
                    stype = "unknown"
                sensor_costs_by_type.setdefault(stype, {})[gid] = cost

            # Prepare select_counts for optimizer (stype -> int or None)
            select_counts_for_optimizer = select_counts or {}

            logger.info("Starting optimization...")
            try:
                result = generalized_optimizer(
                    coverage_map=coverage_map,
                    gateway_costs=gateway_costs,
                    sensor_costs=sensor_costs_by_type,
                    select_counts=select_counts_for_optimizer,
                    require_at_least_one_per_type=False,
                    solver_preference=None,
                    solver_msg=False
                )
            except Exception as e:
                logger.exception("Optimization failed: %s", e)
                QMessageBox.critical(None, "Optimization Failed", f"Optimization failed:\n{e}")
                return

            # Present results
            status = result.get("status", "Unknown")
            selected_gateways = result.get("selected_gateways", [])
            selected_sensors = result.get("selected_sensors", {})

            # Build readable outputs
            gw_lines = []
            for gw in selected_gateways:
                cost = gateway_costs.get(gw, "N/A")
                pos = gateway_positions.get(gw, ("N/A", "N/A"))
                gw_lines.append(f"Gateway {gw} @ {pos}  cost={cost}")

            sensor_lines = []
            for stype, gids in selected_sensors.items():
                for gid in gids:
                    cost = sensor_costs_by_type.get(stype, {}).get(gid, "N/A")
                    pos = sensor_positions.get(gid, ("N/A", "N/A"))
                    sensor_lines.append(f"{stype} sensor {gid} @ {pos} cost={cost}")

            summary = f"Status: {status}\n\nSelected Gateways:\n"
            summary += ("\n".join(gw_lines) if gw_lines else " None\n")
            summary += "\n\nSelected Sensors:\n"
            summary += ("\n".join(sensor_lines) if sensor_lines else " None\n")

            logger.info("Optimization finished: %s", status)
            logger.debug("Selected gateways: %s", selected_gateways)
            logger.debug("Selected sensors: %s", selected_sensors)

            QMessageBox.information(None, "NetSense Result", summary)

        except Exception as ex_main:
            # Catch-all
            logger.exception("Unhandled error in NetSense.run(): %s", ex_main)
            tb = traceback.format_exc()
            QMessageBox.critical(None, "NetSense Error", f"An unexpected error occurred:\n{ex_main}\n\n{tb}")
            return
