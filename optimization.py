from pulp import LpProblem, LpVariable, LpMinimize, lpSum, LpBinary
from .logger import logger


def optimize_gateways_and_sensors(
    coverage_map,
    water_to_select=None,
    humidity_to_select=None,
):
    """
    Optimize selection of gateways and sensors based on viewshed coverage_map.

    coverage_map format:
        {
          gateway_id: {
            "water":   [water_sensor_ids],
            "humidity":[humidity_sensor_ids]
          },
          ...
        }

    water_to_select:   int or None  → desired number of water sensors
    humidity_to_select:int or None  → desired number of humidity sensors

    Returns:
        selected_gateways: [gateway_ids]
        selected_sensors: {
            "water":   [water_sensor_ids],
            "humidity":[humidity_sensor_ids]
        }
    """

    logger.info("Optimization process started")

    gateway_ids = list(coverage_map.keys())
    logger.debug(f"Number of gateways received: {len(gateway_ids)}")

    # Collect unique sensor IDs for each type
    water_ids = sorted(
        set(s for v in coverage_map.values() for s in v.get("water", []))
    )
    humidity_ids = sorted(
        set(s for v in coverage_map.values() for s in v.get("humidity", []))
    )

    logger.debug(f"Unique water sensor IDs: {water_ids}")
    logger.debug(f"Unique humidity sensor IDs: {humidity_ids}")

    if not water_ids and not humidity_ids:
        logger.warning("No visible sensors found in coverage_map. Returning empty selection.")
        return [], {"water": [], "humidity": []}

    # If user asked for more sensors than exist, clip to max available
    if water_to_select is not None and water_to_select > len(water_ids):
        logger.warning(
            f"Requested {water_to_select} water sensors, but only {len(water_ids)} available. "
            f"Clipping to {len(water_ids)}."
        )
        water_to_select = len(water_ids)

    if humidity_to_select is not None and humidity_to_select > len(humidity_ids):
        logger.warning(
            f"Requested {humidity_to_select} humidity sensors, but only {len(humidity_ids)} available. "
            f"Clipping to {len(humidity_ids)}."
        )
        humidity_to_select = len(humidity_ids)

    # Create optimization model
    model = LpProblem("NetSense_Optimization", LpMinimize)

    # Decision variables: gateways
    x = {gw: LpVariable(f"x_gw_{gw}", cat=LpBinary) for gw in gateway_ids}

    # Decision variables: sensors
    y_w = {s: LpVariable(f"y_w_{s}", cat=LpBinary) for s in water_ids}
    y_h = {s: LpVariable(f"y_h_{s}", cat=LpBinary) for s in humidity_ids}

    # Objective: minimize number of gateways + number of selected sensors
    model += (
        lpSum([x[gw] for gw in gateway_ids]) +
        lpSum([y_w[s] for s in water_ids]) +
        lpSum([y_h[s] for s in humidity_ids])
    ), "Total_Cost"

    # Constraints: water sensors — only selectable if some gateway sees them
    for s in water_ids:
        gateways_covering = [gw for gw in gateway_ids if s in coverage_map[gw].get("water", [])]
        if gateways_covering:
            model += y_w[s] <= lpSum([x[gw] for gw in gateways_covering])
            logger.debug(f"Water sensor {s} covered by gateways: {gateways_covering}")
        else:
            model += y_w[s] == 0
            logger.debug(f"Water sensor {s} not covered by any gateway; forced to 0")

    # Constraints: humidity sensors
    for s in humidity_ids:
        gateways_covering = [gw for gw in gateway_ids if s in coverage_map[gw].get("humidity", [])]
        if gateways_covering:
            model += y_h[s] <= lpSum([x[gw] for gw in gateways_covering])
            logger.debug(f"Humidity sensor {s} covered by gateways: {gateways_covering}")
        else:
            model += y_h[s] == 0
            logger.debug(f"Humidity sensor {s} not covered by any gateway; forced to 0")

    # -----------------------------
    # How many sensors to select?
    # -----------------------------

    # If user gave an exact number → enforce equality
    if water_to_select is not None and water_ids:
        model += lpSum([y_w[s] for s in water_ids]) == water_to_select, "Num_water_sensors_exact"
    elif water_ids:
        # fallback: at least 1 water sensor
        model += lpSum([y_w[s] for s in water_ids]) >= 1, "At_least_one_water_sensor"

    if humidity_to_select is not None and humidity_ids:
        model += lpSum([y_h[s] for s in humidity_ids]) == humidity_to_select, "Num_humidity_sensors_exact"
    elif humidity_ids:
        model += lpSum([y_h[s] for s in humidity_ids]) >= 1, "At_least_one_humidity_sensor"

    # Solve
    logger.info("Solving optimization model...")
    model.solve()
    logger.info(f"Solver status: {model.status}")

    # Extract solution
    selected_gateways = [gw for gw in gateway_ids if x[gw].value() == 1]
    selected_water = [s for s in water_ids if y_w[s].value() == 1]
    selected_humidity = [s for s in humidity_ids if y_h[s].value() == 1]

    logger.info(f"Selected gateways: {selected_gateways}")
    logger.info(f"Selected water sensors: {selected_water}")
    logger.info(f"Selected humidity sensors: {selected_humidity}")

    selected_sensors = {
        "water": selected_water,
        "humidity": selected_humidity
    }

    return selected_gateways, selected_sensors
