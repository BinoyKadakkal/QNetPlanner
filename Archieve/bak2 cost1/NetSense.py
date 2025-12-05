# NetSense.py
import os
from qgis.PyQt.QtWidgets import QAction, QMessageBox
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtCore import Qt

from .NetSense_dialog import NetSenseDialog
from .processing_utils import run_viewshed_analysis
from .costs import compute_all_costs_pipeline
from .optimization import generalized_optimizer
from .logger import logger


class NetSense:
    """
    NetSense plugin main class.

    Responsibilities:
      - initialize plugin GUI (toolbar icon & menu)
      - show dialog
      - orchestrate processing: viewshed -> costs -> optimize (iterative refinement)
      - show results
    """

    def __init__(self, iface):
        """
        iface : QGIS interface passed by QGIS when plugin is loaded
        """
        self.iface = iface
        self.plugin_dir = os.path.dirname(__file__)
        self.action = None
        self.dlg = NetSenseDialog()
        logger.info("Initializing NetSense plugin")

    def initGui(self):
        """Add action (icon/menu) to QGIS GUI."""
        icon_path = os.path.join(self.plugin_dir, "icon.png")
        if os.path.exists(icon_path):
            icon = QIcon(icon_path)
        else:
            icon = QIcon()  # empty icon; logger will warn
            logger.warning(f"Icon file not found at {icon_path}")

        self.action = QAction(icon, "NetSense", self.iface.mainWindow())
        self.action.setObjectName("NetSense_action")
        self.action.triggered.connect(self.run)
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu("&NetSense", self.action)
        logger.info("NetSense plugin added to QGIS GUI")

    def unload(self):
        """Remove plugin menu and toolbar icon."""
        if self.action is not None:
            self.iface.removeToolBarIcon(self.action)
            self.iface.removePluginMenu("&NetSense", self.action)
            logger.info("NetSense plugin removed from GUI")

    # -------------------------
    # Helpers to read dialog UI
    # -------------------------
    def _build_sensor_files_and_counts(self):
        """
        Build two dicts from dialog:
          - sensor_files_dict: stype -> [file1, file2, ...]
          - select_counts: stype -> int or None (None means no exact requirement)
          - sensor_type_other_costs: stype -> float (0..10)
        Reads self.dlg.sensor_config if present, otherwise rebuilds from sensorTable UI.
        """
        cfg = getattr(self.dlg, "sensor_config", None)
        if not cfg:
            # fallback: rebuild from table if sensor_config missing
            cfg = {}
            if hasattr(self.dlg, "sensorTable"):
                for r in range(self.dlg.sensorTable.rowCount()):
                    stype_item = self.dlg.sensorTable.item(r, 0)
                    stype = stype_item.text() if stype_item else f"sensor_{r}"
                    files_text = self.dlg.sensorTable.item(r, 1).text() if self.dlg.sensorTable.item(r, 1) else ""
                    files = files_text.split(";") if files_text else []
                    spin = self.dlg.sensorTable.cellWidget(r, 3)
                    count = spin.value() if hasattr(spin, "value") else 0
                    other_spin = self.dlg.sensorTable.cellWidget(r, 5) if self.dlg.sensorTable.columnCount() >= 6 else None
                    other_cost = float(other_spin.value()) if other_spin is not None else 0.0
                    cfg[stype] = {"files": files, "count": count, "other_cost": other_cost}
            else:
                logger.warning("No sensor_config and no sensorTable found in dialog UI")
                cfg = {}

        sensor_files_dict = {}
        select_counts = {}
        sensor_type_other_costs = {}

        for stype, info in cfg.items():
            files = info.get("files") or []
            cnt = info.get("count", 0)
            other = info.get("other_cost", 0.0)
            sensor_files_dict[stype] = files
            select_counts[stype] = int(cnt) if cnt and int(cnt) > 0 else None
            sensor_type_other_costs[stype] = float(other or 0.0)

        return sensor_files_dict, select_counts, sensor_type_other_costs

    # -------------------------
    # Main run flow
    # -------------------------
    def run(self):
        """
        Called when plugin action is triggered.
        Orchestrates:
            - show dialog
            - run viewshed analysis
            - compute costs
            - run optimizer iteratively (refine sensor costs by selected gateways)
            - show results
        """
        logger.info("NetSense plugin run started")

        # Show dialog
        ok = self.dlg.exec_()
        if not ok:
            logger.info("User canceled the dialog, exiting plugin")
            return

        # Read inputs from dialog
        gateway_file = self.dlg.gatewayPath.text().strip() if hasattr(self.dlg, "gatewayPath") else ""
        dem_file = self.dlg.demPath.text().strip() if hasattr(self.dlg, "demPath") else ""
        # gateway extra cost (global)
        gw_other_spin = getattr(self.dlg, "gatewayOtherCostSpin", None)
        gateway_other_cost_val = float(gw_other_spin.value()) if gw_other_spin is not None else 0.0

        sensor_files_dict, select_counts, sensor_type_other_costs = self._build_sensor_files_and_counts()

        # Validate minimal inputs
        if not gateway_file:
            QMessageBox.warning(None, "NetSense - Missing Input", "Please select a Gateway file.")
            logger.warning("Missing Gateway file")
            return
        if not dem_file:
            QMessageBox.warning(None, "NetSense - Missing Input", "Please select a DEM raster.")
            logger.warning("Missing DEM file")
            return
        if not sensor_files_dict:
            QMessageBox.warning(None, "NetSense - Missing Input", "Please add at least one sensor type and file.")
            logger.warning("No sensor files provided")
            return

        logger.info(f"Gateway: {gateway_file}, DEM: {dem_file}, sensor types: {list(sensor_files_dict.keys())}")

        # Step 1: Viewshed analysis (coverage_map etc.)
        try:
            coverage_map, reverse_sensor_map, gateway_positions, sensor_positions, viewshed_paths = \
                run_viewshed_analysis(gateway_file, sensor_files_dict, dem_file)
        except Exception as e:
            logger.error(f"Viewshed Analysis Failed: {e}")
            QMessageBox.critical(None, "NetSense - Viewshed Failed", f"Viewshed analysis failed:\n{e}")
            return

        logger.info("Viewshed analysis completed.")

        # Step 2: initial costs (use all gateways as baseline for distances)
        baseline_gw_selection = list(gateway_positions.keys())
        try:
            costs_out = compute_all_costs_pipeline(
                dem_path=dem_file,
                gateway_positions=gateway_positions,
                sensor_positions=sensor_positions,
                viewshed_paths=viewshed_paths,
                coverage_map=coverage_map,
                gateway_selection_for_sensor_distances=baseline_gw_selection,
                gateway_other_cost=gateway_other_cost_val,
                sensor_type_other_costs=sensor_type_other_costs,
                reverse_sensor_map=reverse_sensor_map
            )
        except Exception as e:
            logger.error(f"Cost computation failed: {e}")
            QMessageBox.critical(None, "NetSense - Cost Failed", f"Cost computation failed:\n{e}")
            return

        # Gateway costs: {gw_id: cost}, sensor_costs_flat: {global_sensor_id: cost}
        gateway_costs = costs_out.get("gateway_costs", {})
        sensor_costs_flat = costs_out.get("sensor_costs", {})

        # Re-shape sensor costs into per-type mapping required by optimizer: {stype: {gid: cost}}
        sensor_costs_by_type = {}
        for gid, cost in sensor_costs_flat.items():
            stype, orig = reverse_sensor_map.get(gid, (None, None))
            if stype is None:
                # fallback: unknown mapping - place under 'unknown'
                stype = "unknown"
            sensor_costs_by_type.setdefault(stype, {})[gid] = cost

        logger.info("Initial costs computed. Starting optimizer (iterative refinement).")

        # Step 3: iterative optimizer refinement (sensor distance depends on selected gateways)
        max_iters = 4
        prev_selected_gateways = None
        result = None

        # Solver preference: you can set a specific path or leave None to let PuLP pick default
        # If your system has cbc in /usr/bin/cbc, you can pass solver_preference=("CBC","/usr/bin/cbc")
        solver_pref = None

        for iteration in range(1, max_iters + 1):
            logger.info(f"Optimization iteration {iteration}")

            try:
                result = generalized_optimizer(
                    coverage_map=coverage_map,
                    gateway_costs=gateway_costs,
                    sensor_costs=sensor_costs_by_type,
                    select_counts=select_counts,
                    require_at_least_one_per_type=False,
                    solver_preference=solver_pref,
                    solver_msg=False
                )
            except Exception as e:
                logger.error(f"Optimizer raised exception: {e}")
                QMessageBox.critical(None, "NetSense - Optimization Failed", f"Optimization failed:\n{e}")
                return

            status = result.get("status", "Unknown")
            logger.info(f"Optimizer status: {status}")

            if status.lower().startswith("optimal") or status == "Optimal Solution Found" or status == "Optimal":
                selected_gateways = result.get("selected_gateways", [])
                selected_sensors = result.get("selected_sensors", {})
                logger.info(f"Iteration {iteration} selected gateways: {selected_gateways}")
            else:
                # Infeasible or other status: break and show message
                logger.warning(f"Optimizer did not find an optimal solution (status={status})")
                break

            # Convergence check
            if prev_selected_gateways is not None and set(prev_selected_gateways) == set(selected_gateways):
                logger.info("Gateway selection stabilized; finishing iterative refinement.")
                break

            prev_selected_gateways = list(selected_gateways)

            # Recompute sensor costs based on distances to selected gateways (more accurate)
            try:
                costs_out2 = compute_all_costs_pipeline(
                    dem_path=dem_file,
                    gateway_positions=gateway_positions,
                    sensor_positions=sensor_positions,
                    viewshed_paths=viewshed_paths,
                    coverage_map=coverage_map,
                    gateway_selection_for_sensor_distances=selected_gateways,
                    gateway_other_cost=gateway_other_cost_val,
                    sensor_type_other_costs=sensor_type_other_costs,
                    reverse_sensor_map=reverse_sensor_map
                )
            except Exception as e:
                logger.error(f"Recomputing costs failed in iteration {iteration}: {e}")
                QMessageBox.critical(None, "NetSense - Cost Refine Failed", f"Cost recomputation failed:\n{e}")
                return

            sensor_costs_flat2 = costs_out2.get("sensor_costs", {})
            # re-shape to per-type map for optimizer
            sensor_costs_by_type = {}
            for gid, cost in sensor_costs_flat2.items():
                stype, orig = reverse_sensor_map.get(gid, (None, None))
                if stype is None:
                    stype = "unknown"
                sensor_costs_by_type.setdefault(stype, {})[gid] = cost

            # Optionally re-evaluate gateway costs too (not done here). gateway_costs unchanged.

        # End iterative optimization loop
        if not result:
            QMessageBox.critical(None, "NetSense", "Optimization did not produce a result.")
            return

        # Map selected sensor global IDs back to human-friendly info using reverse_sensor_map
        readable = {}
        sel_sensors = result.get("selected_sensors", {})
        for stype, gids in sel_sensors.items():
            readable[stype] = []
            for gid in gids:
                tup = reverse_sensor_map.get(gid)
                if tup:
                    readable[stype].append({"orig_feature_id": tup[1]})
                else:
                    readable[stype].append({"global_id": gid})

        # Display results to user
        msg_lines = []
        msg_lines.append(f"Status: {result.get('status')}")
        msg_lines.append(f"Selected Gateways: {result.get('selected_gateways')}")
        msg_lines.append("")
        msg_lines.append("Selected Sensors (per type; shown as original feature id):")
        for stype, items in readable.items():
            msg_lines.append(f"  {stype}: {items}")

        final_message = "\n".join(msg_lines)
        QMessageBox.information(None, "NetSense Result", final_message)
        logger.info("NetSense optimization complete.")
