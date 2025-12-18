# NetSense.py
import os
import traceback
from qgis.PyQt import QtWidgets # type: ignore
from qgis.PyQt.QtWidgets import QAction, QMessageBox # type: ignore
from qgis.PyQt.QtGui import QIcon # type: ignore

from .NetSense_dialog import NetSenseDialog
from .processing_utils import run_viewshed_analysis, reproject_if_needed
from .costs import compute_all_costs_pipeline
from .optimization import generalized_optimizer
from .logger import logger


from .io_utils import save_results_geojson
import shutil
from qgis.core import QgsRasterLayer, QgsProject

def export_selected_viewsheds(
    viewshed_paths: dict,
    selected_gateways: list,
    output_dir: str,
    iface=None
):
    """
    Export viewshed rasters ONLY for selected gateways.
    """
    vs_dir = os.path.join(output_dir, "viewsheds")
    os.makedirs(vs_dir, exist_ok=True)

    exported = {}

    for gw_id in selected_gateways:
        src = viewshed_paths.get(gw_id)

        if not src or not os.path.exists(src):
            logger.warning("Viewshed missing for gateway %s", gw_id)
            continue

        dst = os.path.join(vs_dir, f"viewshed_gateway_{gw_id}.tif")
        shutil.copy(src, dst)
        exported[gw_id] = dst

        # Load into QGIS
        rl = QgsRasterLayer(dst, f"Viewshed_Gateway_{gw_id}")
        if rl.isValid():
            QgsProject.instance().addMapLayer(rl)

    logger.info("Exported %d viewsheds", len(exported))
    return exported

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
        
        dlg = NetSenseDialog(parent=self.iface.mainWindow())
        try:
            # Show dialog; if user cancels, exit quietly
            ok = dlg.exec_()
            if not ok:
                logger.info("User canceled the dialog, exiting plugin")
                return

            # Gather inputs from dialog
            gateway_file = None
            dem_file = None
            try:
                gateway_layer = dlg.get_selected_gateway_layer()
            except Exception:
                logger.debug("gatewayPath not available in UI")
            try:
                dem_layer = dlg.get_selected_dem_layer()
            except Exception:
                logger.debug("demPath not available in UI")

            sensor_files_dict, select_counts = dlg.get_sensor_files_dict_and_counts()
            
            # Validate essential inputs
            if gateway_layer is None:
                QMessageBox.warning(None, "Missing input", "Please select a gateway layer.")
                return

            if dem_layer is None:
                QMessageBox.warning(None, "Missing input", "Please select a DEM layer.")
                return

            if not sensor_files_dict or all(len(v) == 0 for v in sensor_files_dict.values()):
                QMessageBox.warning(None, "Missing input", "Please add at least one sensor type and attach file(s).")
                logger.warning("No sensor files provided")
                return

            dem = dem_layer
            if not dem.isValid():
                QMessageBox.critical(None, "Invalid DEM", f"Could not load DEM: {dem_file}")
                logger.error("DEM failed to load: %s", dem_file)
                return

            # ---- VALIDATION: ensure at least one sensor layer selected ----
            if not sensor_files_dict or all(len(v) == 0 for v in sensor_files_dict.values()):
                QMessageBox.warning(
                    None,
                    "Missing sensor layers",
                    "Please select at least one sensor layer (dropdown or browse)."
                )
                return
            
            gateway_file = gateway_layer.source()
            dem_file = dem_layer.source()

            logger.info(
                "Dialog inputs: gateway=%s dem=%s sensor_types=%s",
                gateway_file, dem_file, list(sensor_files_dict.keys())
            )
            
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
                ) = run_viewshed_analysis(
                        gateway_file,
                        sensor_files_dict,
                        dem_file
                )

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

            # -------------------------------------------------
            # Export viewsheds for SELECTED gateways only
            # -------------------------------------------------
            # Use the same folder where GeoJSON will be saved
            # (ask later, but keep path ready)
            temp_out_dir = os.path.dirname(out_path) if 'out_path' in locals() else self.plugin_dir

            try:
                exported_viewsheds = export_selected_viewsheds(
                    viewshed_paths=viewshed_paths,
                    selected_gateways=selected_gateways,
                    output_dir=temp_out_dir,
                    iface=self.iface
                )
                logger.info("Viewshed rasters exported: %s", exported_viewsheds)
            except Exception as e:
                logger.exception("Failed to export viewsheds: %s", e)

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

            #QMessageBox.information(None, "NetSense Result", summary)

        except Exception as ex_main:
            # Catch-all
            logger.exception("Unhandled error in NetSense.run(): %s", ex_main)
            tb = traceback.format_exc()
            QMessageBox.critical(None, "NetSense Error", f"An unexpected error occurred:\n{ex_main}\n\n{tb}")
            return


                # Ask user where to save results (GeoJSON single file)
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(
            None,
            "Save NetSense result (GeoJSON)",
            "",
            "GeoJSON (*.geojson *.json)"
        )
        if not out_path:
            logger.info("User cancelled save dialog")
            return

        # -------------------------------------------------
        # Export viewsheds for SELECTED gateways (FINAL)
        # -------------------------------------------------
        out_dir = os.path.dirname(out_path)

        try:
            exported_viewsheds = export_selected_viewsheds(
                viewshed_paths=viewshed_paths,
                selected_gateways=selected_gateways,
                output_dir=out_dir,
                iface=self.iface
            )
            QMessageBox.information(
                None,
                "NetSense",
                f"Exported {len(exported_viewsheds)} viewshed rasters to:\n{os.path.join(out_dir, 'viewsheds')}"
            )
        except Exception as e:
            logger.exception("Failed to export viewsheds: %s", e)
            QMessageBox.warning(
                None,
                "Viewshed Export Failed",
                f"Viewsheds could not be exported:\n{e}"
            )

        # Build assigned_map (best-effort: list of gateways covering each sensor from coverage_map)
        assigned_map = {}
        # coverage_map: {gw_id: {stype: [sensor_gid,...], ...}, ...}
        for gw_id, stype_map in (coverage_map or {}).items():
            for stype, gids in stype_map.items():
                for gid in gids:
                    # ensure gid is int-keyed
                    try:
                        gid_int = int(gid)
                    except Exception:
                        gid_int = gid
                    assigned_map.setdefault(gid_int, set()).add(int(gw_id))

        # convert sets to sorted lists (writer expects lists/strings)
        for gid, s in list(assigned_map.items()):
            assigned_map[gid] = sorted(list(s))

        # -----------------------
        # Normalize final cost dicts
        # -----------------------
        # sensor_costs_flat is expected to be {gid: cost}
        final_sensor_costs = {}
        if sensor_costs_flat:
            for k, v in sensor_costs_flat.items():
                try:
                    final_sensor_costs[int(k)] = float(v) if v is not None else None
                except Exception:
                    final_sensor_costs[k] = v

        # gateway_costs is expected to be {gw_id: cost} (or list). Normalize to dict int->float
        final_gateway_costs = {}
        if isinstance(gateway_costs, dict):
            for k, v in gateway_costs.items():
                try:
                    final_gateway_costs[int(k)] = float(v) if v is not None else None
                except Exception:
                    final_gateway_costs[k] = v
        elif isinstance(gateway_costs, (list, tuple)):
            # map list entries to available gateway_positions order (best-effort)
            gw_ids = list(gateway_positions.keys())
            for idx, gw_id in enumerate(gw_ids):
                if idx < len(gateway_costs):
                    try:
                        final_gateway_costs[int(gw_id)] = float(gateway_costs[idx])
                    except Exception:
                        final_gateway_costs[int(gw_id)] = gateway_costs[idx]
                else:
                    final_gateway_costs[int(gw_id)] = None
        else:
            # unknown structure: try scalar
            try:
                scalar = float(gateway_costs)
                for gw_id in gateway_positions.keys():
                    final_gateway_costs[int(gw_id)] = scalar
            except Exception:
                # leave empty mapping
                for gw_id in gateway_positions.keys():
                    final_gateway_costs[int(gw_id)] = None

        # Debugging: inspect keys and missing matches
        logger.debug("DEBUG: sample sensor_positions keys (first 10): %s", list(sensor_positions.keys())[:10])
        logger.debug("DEBUG: sample final_sensor_costs keys (first 20): %s", list(final_sensor_costs.keys())[:20])
        logger.debug("DEBUG: sample final_gateway_costs keys (first 20): %s", list(final_gateway_costs.keys())[:20])

        # check key type mismatches (sensors)
        sp_keys = set()
        try:
            sp_keys = set(int(k) for k in sensor_positions.keys())
        except Exception:
            sp_keys = set(sensor_positions.keys())
        fc_keys = set()
        try:
            fc_keys = set(int(k) for k in final_sensor_costs.keys())
        except Exception:
            fc_keys = set(final_sensor_costs.keys())
        missing = sp_keys - fc_keys
        logger.debug("DEBUG: keys in sensor_positions not in final_sensor_costs (sample 10): %s", list(missing)[:10])

        # Save results to GeoJSON
        try:
            saved = save_results_geojson(
                out_geojson_path=out_path,
                gateway_positions=gateway_positions,
                gateway_attr_costs=gateway_attr_costs,
                selected_gateways=selected_gateways,
                sensor_positions=sensor_positions,
                sensor_attr_costs=sensor_attr_costs,
                selected_sensors=selected_sensors,
                reverse_sensor_map=reverse_sensor_map,
                coverage_map=coverage_map,
                final_gateway_costs=final_gateway_costs,
                final_sensor_costs=final_sensor_costs,
                assigned_map=assigned_map,
                crs=dem.crs(),
                open_in_qgis=True,
                iface=self.iface
            )
            QMessageBox.information(None, "NetSense", f"Results saved to:\n{saved}")
            logger.info("Results saved to %s", saved)
        except Exception as e:
            logger.exception("Failed to save results geojson: %s", e)
            QMessageBox.critical(None, "Save Failed", f"Failed to save results:\n{e}")
            return
