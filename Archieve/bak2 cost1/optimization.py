# optimization.py
from typing import Dict, List, Optional, Tuple, Any
import logging

logger = logging.getLogger("NetSense.optimization")

try:
    import pulp
    from pulp import LpProblem, LpMinimize, LpVariable, lpSum, LpBinary, PULP_CBC_CMD
except Exception as e:
    logger.error("PuLP not available: %s", e)
    raise

def _build_solver(solver_preference: Optional[Any], msg: bool = False):
    """
    Build a pulp solver instance based on solver_preference.
    solver_preference can be:
      - None (use default PULP_CBC_CMD with msg=msg)
      - a tuple ("CBC", "/path/to/cbc")
      - a string "/path/to/cbc"
    Returns a pulp solver instance or raises if none works.
    """
    if solver_preference:
        # tuple style
        if isinstance(solver_preference, tuple) and len(solver_preference) >= 2:
            name, path = solver_preference[0], solver_preference[1]
            if name.upper() == "CBC" or path:
                try:
                    return PULP_CBC_CMD(path=path, msg=msg)
                except Exception as e:
                    logger.warning("Failed to use CBC at %s: %s", path, e)
        # string path style
        if isinstance(solver_preference, str):
            try:
                return PULP_CBC_CMD(path=solver_preference, msg=msg)
            except Exception as e:
                logger.warning("Failed to use CBC at %s: %s", solver_preference, e)

    # fallback to default CBC with message flag
    try:
        return PULP_CBC_CMD(msg=msg)
    except Exception as e:
        logger.error("PULP_CBC_CMD not usable: %s", e)
        raise

def generalized_optimizer(
    coverage_map: Dict[int, Dict[str, List[int]]],
    gateway_costs: Dict[int, float],
    sensor_costs: Dict[str, Dict[int, float]],
    select_counts: Optional[Dict[str, Optional[int]]] = None,
    require_at_least_one_per_type: bool = False,
    solver_preference: Optional[Any] = None,
    solver_msg: bool = False
) -> Dict:
    """
    Generalized ILP optimizer.

    Parameters
    ----------
    coverage_map :
        { gateway_id: { sensor_type: [global_sensor_id,...], ... }, ... }
    gateway_costs :
        { gateway_id: cost (0..10) }
    sensor_costs :
        { sensor_type: { global_sensor_id: cost (0..10), ... }, ... }
    select_counts :
        { sensor_type: int_or_None }  If int provided -> EXACT number of sensors of that type must be selected.
        If None or not present -> no exact constraint for that type.
    require_at_least_one_per_type :
        if True and select_counts[stype] is None -> enforce sum(selected sensors of that type) >= 1
    solver_preference :
        Optional solver preference (see _build_solver)
    solver_msg :
        Pass-through to solver verbosity.

    Returns
    -------
    {
      "status": status_string,
      "pulp_status": pulp status code,
      "objective": objective_value (float) or None,
      "selected_gateways": [gw_id, ...],
      "selected_sensors": { sensor_type: [global_sensor_id,...], ... }
    }
    """
    logger.info("Starting generalized_optimizer")
    # Flatten sensors and build sensor->covering gateways
    # sensor_costs: {stype: {gid: cost}}
    sensor_global_ids = set()
    for stype, mapping in sensor_costs.items():
        sensor_global_ids.update(mapping.keys())
    sensor_global_ids = sorted(sensor_global_ids)

    # Build mapping sensor_gid -> type
    sensor_gid_to_type: Dict[int, str] = {}
    for stype, mapping in sensor_costs.items():
        for gid in mapping.keys():
            sensor_gid_to_type[gid] = stype

    # Build sensor -> list of gateways that cover it, using coverage_map
    sensor_to_gateways: Dict[int, List[int]] = {gid: [] for gid in sensor_global_ids}
    for gw, stype_map in coverage_map.items():
        for stype, gid_list in stype_map.items():
            for gid in gid_list:
                # Only include sensors we know costs for (safe)
                if gid in sensor_to_gateways:
                    sensor_to_gateways[gid].append(gw)

    # Create ILP
    model = LpProblem("NetSense_Generalized", LpMinimize)

    # Gateway binary variables
    x_vars = {gw: LpVariable(f"x_gw_{gw}", cat=LpBinary) for gw in gateway_costs.keys()}

    # Sensor binary variables (one per sensor global id)
    y_vars = {gid: LpVariable(f"y_s_{gid}", cat=LpBinary) for gid in sensor_global_ids}

    # Objective: minimize sum gateway costs + sum selected sensor costs
    obj_terms = []
    for gw, var in x_vars.items():
        cost = float(gateway_costs.get(gw, 0.0) or 0.0)
        obj_terms.append(cost * var)
    for stype, mapping in sensor_costs.items():
        for gid, cost in mapping.items():
            if gid in y_vars:
                obj_terms.append(float(cost or 0.0) * y_vars[gid])

    model += lpSum(obj_terms), "TotalCost"

    # Constraints:
    # 1) sensor selection only if covered by at least one selected gateway:
    for gid, y in y_vars.items():
        coverings = sensor_to_gateways.get(gid, [])
        if coverings:
            model += y <= lpSum([x_vars[gw] for gw in coverings]), f"cover_sensor_{gid}"
        else:
            # no gateway can cover this sensor -> cannot select it
            model += y == 0, f"nocover_sensor_{gid}"

    # 2) Per-type selection constraints (exact or at least one if requested)
    select_counts = select_counts or {}
    # Build per-type sensor lists
    sensors_by_type: Dict[str, List[int]] = {}
    for gid, stype in sensor_gid_to_type.items():
        sensors_by_type.setdefault(stype, []).append(gid)

    for stype, gids in sensors_by_type.items():
        required = select_counts.get(stype, None)
        if required is not None:
            # Require exactly 'required' sensors selected for this type
            model += lpSum([y_vars[gid] for gid in gids if gid in y_vars]) == int(required), f"select_count_{stype}"
        else:
            if require_at_least_one_per_type:
                model += lpSum([y_vars[gid] for gid in gids if gid in y_vars]) >= 1, f"at_least_one_{stype}"
            # otherwise no constraint for this type

    # Optionally require at least one gateway selected if any sensors required
    # (useful to avoid trivial zero-solution)
    if any(select_counts.get(stype) for stype in select_counts):
        # if any specific counts > 0, require at least one gateway
        model += lpSum([x_vars[gw] for gw in x_vars.keys()]) >= 1, "at_least_one_gateway"

    # Solve model
    try:
        solver = _build_solver(solver_preference, msg=solver_msg)
        status = model.solve(solver)
    except Exception as ex:
        # try default solver without any path options
        logger.warning("Solver selection failed (%s). Retrying default CBC.", ex)
        try:
            solver = PULP_CBC_CMD(msg=solver_msg)
            status = model.solve(solver)
        except Exception as e2:
            logger.error("All solver attempts failed: %s", e2)
            return {
                "status": "SolverFailure",
                "pulp_status": None,
                "objective": None,
                "selected_gateways": [],
                "selected_sensors": {}
            }

    pulp_status = pulp.LpStatus[model.status] if hasattr(pulp, "LpStatus") else model.status
    logger.info("Solver finished with status: %s", pulp_status)

    # Collect solution
    selected_gateways = [gw for gw, var in x_vars.items() if var.value() == 1]
    selected_sensors_by_type: Dict[str, List[int]] = {}
    for stype in sensors_by_type.keys():
        selected_sensors_by_type[stype] = []
    for gid, var in y_vars.items():
        if var.value() == 1:
            stype = sensor_gid_to_type.get(gid, "unknown")
            selected_sensors_by_type.setdefault(stype, []).append(gid)

    # Objective value
    try:
        obj_val = float(pulp.value(model.objective))
    except Exception:
        obj_val = None

    result = {
        "status": str(pulp_status),
        "pulp_status": getattr(model, "status", None),
        "objective": obj_val,
        "selected_gateways": selected_gateways,
        "selected_sensors": selected_sensors_by_type
    }
    logger.info("Optimization result: gateways=%s sensors=%s obj=%s", selected_gateways, selected_sensors_by_type, obj_val)
    return result
