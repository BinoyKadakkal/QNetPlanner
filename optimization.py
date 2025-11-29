from pulp import LpProblem, LpMinimize, LpVariable, lpSum, LpBinary
from .logger import logger

def optimize_gateways_and_sensors(coverage_map):
    logger.info("Optimization process started")

    try:
        num_gateways = len(coverage_map)
        logger.debug(f"Number of gateways received: {num_gateways}")

        # Extract total number of unique sensors
        all_sensor_ids = set(sum([v["visible_sensors"] for v in coverage_map.values()], []))
        num_sensors = len(all_sensor_ids)
        logger.debug(f"Number of unique sensors detected: {num_sensors}")

        # Create optimization model
        model = LpProblem("NetSense_Optimization", LpMinimize)
        logger.debug("Optimization model created")

        # Decision variables
        x = [LpVariable(f"x_{i}", cat=LpBinary) for i in range(num_gateways)]
        y = [LpVariable(f"y_{j}", cat=LpBinary) for j in range(num_sensors)]
        logger.debug("Decision variables created")

        # Objective: Minimize gateways + sensors
        model += lpSum(x) + lpSum(y), "Total_Cost"
        logger.debug("Objective function added to the model")

        # Constraints: sensor j only active if at least one covering gateway is active
        for j in range(num_sensors):
            gateways_covering = [i for i, v in coverage_map.items() if j in v["visible_sensors"]]

            if gateways_covering:
                logger.debug(f"Sensor {j} is covered by gateways: {gateways_covering}")
                model += y[j] <= lpSum([x[i] for i in gateways_covering])
            else:
                logger.warning(f"Sensor {j} is NOT covered by any gateway. Forcing it to zero.")
                model += y[j] == 0

        # Solve the model
        logger.info("Starting solver...")
        model.solve()
        logger.info("Solver finished")

        # Extract results
        selected_gateways = [i for i in range(num_gateways) if x[i].value() == 1]
        selected_sensors = [j for j in range(num_sensors) if y[j].value() == 1]

        logger.info(f"Selected gateways: {selected_gateways}")
        logger.info(f"Selected sensors: {selected_sensors}")

        return selected_gateways, selected_sensors

    except Exception as e:
        logger.error(f"Error during optimization: {str(e)}")
        raise
