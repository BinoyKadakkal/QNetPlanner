from pulp import LpProblem, LpVariable, LpMinimize, lpSum, LpBinary, PULP_CBC_CMD, LpStatus

def optimize_gateways(
    num_gateways,
    gateway_costs,
    num_water_sensors,
    num_humidity_sensors,
    water_to_select,
    humidity_to_select,
    sensor_costs_water,
    sensor_costs_humidity,
    coverage_map
):
    # Create optimization model
    model = LpProblem("Gateway_Optimization", LpMinimize)

    # Binary decision variables
    x = [LpVariable(f"Gateway_{i}", cat=LpBinary) for i in range(num_gateways)]
    w = [LpVariable(f"Water_{i}", cat=LpBinary) for i in range(num_water_sensors)]
    h = [LpVariable(f"Humidity_{i}", cat=LpBinary) for i in range(num_humidity_sensors)]

    # Objective: minimize total cost (gateways + sensors)
    model += (
        lpSum([gateway_costs[i] * x[i] for i in range(num_gateways)]) +
        lpSum([sensor_costs_water[i] * w[i] for i in range(num_water_sensors)]) +
        lpSum([sensor_costs_humidity[i] * h[i] for i in range(num_humidity_sensors)])
    ), "Total_Cost"

    # Coverage constraint: a sensor can only be selected if at least one gateway covering it is active
    for i in range(num_water_sensors):
        gateways_covering = [g for g in range(num_gateways) if i in coverage_map[g]["Water"]]
        if gateways_covering:
            model += w[i] <= lpSum([x[g] for g in gateways_covering])
        else:
            model += w[i] == 0  # no gateway covers this one

    for i in range(num_humidity_sensors):
        gateways_covering = [g for g in range(num_gateways) if i in coverage_map[g]["Humidity"]]
        if gateways_covering:
            model += h[i] <= lpSum([x[g] for g in gateways_covering])
        else:
            model += h[i] == 0

    # Selection constraints
    model += lpSum(w) >= water_to_select, "Select_Water_Sensors"
    model += lpSum(h) >= humidity_to_select, "Select_Humidity_Sensors"

    # At least one gateway must be active
    model += lpSum(x) >= 1, "AtLeastOneGateway"

    # Solve
    solver = PULP_CBC_CMD(msg=False)
    model.solve(solver)

    print("\n===== OPTIMIZATION RESULTS =====")
    print("Status:", LpStatus[model.status])

    total_cost = 0

    print("\nOptimal Gateways Selected:")
    for i in range(num_gateways):
        if x[i].value() == 1:
            print(f" ✅ Gateway {i+1} (Cost = {gateway_costs[i]})")
            total_cost += gateway_costs[i]

    print("\nSelected Water Level Sensors:")
    water_selected = [i for i in range(num_water_sensors) if w[i].value() == 1]
    if not water_selected:
        print(" ⚠️  No water sensors selected (check coverage map or constraints)")
    else:
        for i in water_selected:
            print(f" 💧 Water Sensor {i+1} (Cost = {sensor_costs_water[i]})")
            total_cost += sensor_costs_water[i]

    print("\nSelected Humidity Sensors:")
    humidity_selected = [i for i in range(num_humidity_sensors) if h[i].value() == 1]
    if not humidity_selected:
        print(" ⚠️  No humidity sensors selected (check coverage map or constraints)")
    else:
        for i in humidity_selected:
            print(f" 🌫️  Humidity Sensor {i+1} (Cost = {sensor_costs_humidity[i]})")
            total_cost += sensor_costs_humidity[i]

    print(f"\n💰 Total Cost: {total_cost}\n")


# -------------------------------
# INPUT DATA
# -------------------------------
num_gateways = 5
gateway_costs = [1, 3, 6, 7, 2]

num_water_sensors = 10
num_humidity_sensors = 13

water_to_select = 5
humidity_to_select = 7

sensor_costs_water = [1, 9, 6, 8, 3, 8, 3, 9, 2, 3]
sensor_costs_humidity = [9, 4, 7, 3, 2, 4, 2, 8, 1, 9, 4, 2, 6]

# Coverage map
coverage_map = {
    0: {"Water": [0, 3, 4, 6, 8, 9], "Humidity": [0, 4, 6, 8, 10, 11]},
    1: {"Water": [1, 2, 3, 7, 8], "Humidity": [2, 5, 7, 9, 10, 12]},
    2: {"Water": [0, 1, 5, 9], "Humidity": [1, 3, 4, 5, 6, 8]},
    3: {"Water": [2, 4, 6, 8], "Humidity": [0, 2, 4, 6, 10]},
    4: {"Water": [1, 3, 5, 7, 8, 9], "Humidity": [3, 5, 6, 9, 12]},
}

# Run
if __name__ == "__main__":
    optimize_gateways(
        num_gateways,
        gateway_costs,
        num_water_sensors,
        num_humidity_sensors,
        water_to_select,
        humidity_to_select,
        sensor_costs_water,
        sensor_costs_humidity,
        coverage_map
    )
