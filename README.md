# QNetPlanner QGIS Plugin
-----------------------------
## Smart Network Planning Plugin for QGIS


### Description
----------------------
***QNetPlanner*** is a QGIS plugin designed to support optimal network planning by intelligently selecting the minimum number of gateways and sensors required to cover a given area.
It is especially useful for IoT, wireless sensor networks, LPWAN, radio-frequency–based planning, and similar spatial optimization problems.

The plugin prioritizes locations based on cost, elevation, and spatial coverage, helping planners make data-driven deployment decisions directly inside QGIS.

------------------------------------------
### Key Features
- #### Optimal Gateway and Sensor Selection
    Identifies an optimal set of gateways and sensors that ensures maximum spatial coverage while minimizing overall infrastructure requirements.

- #### Cost-Based Prioritization
    Sensor selection is influenced by cost values normalized on a **1–10 scale**, where lower values indicate higher priority in the optimization process.

- #### GIS-Native Workflow
    Operates directly on layers loaded in the active QGIS project, supporting vector and raster datasets without the need for external preprocessing.

- #### Weighted Decision Logic
    Enables multi-criteria decision-making through configurable weights, including:
  - Cost (assigned higher significance)
  - Elevation and terrain influence (assigned lower significance)


- #### Reusable for Multiple Domains
    Although primarily intended for network planning, the underlying optimization logic can be extended to:
  - Infrastructure and facility placement
  - Spatial resource allocation
  - Coverage-based optimization problems





