# Level 1A Wetland Assessment

A QGIS plugin for calculating Level 1A wetland land-cover areas in hectares.

The plugin processes classified polygon layers for a wetland, wetland buffer and wetland catchment. It checks land-cover class values, calculates areas in the required Level 1A order, and copies each result row for pasting into the Level 1A spreadsheet.

## Current status

Experimental vector-only release.

## Requirements

- QGIS 3.x
- Valid projected coordinate reference systems
- Polygon layers for:
  - wetland
  - buffer
  - catchment
- A land-cover class field in each layer

## Main features

- Separate class-field selector for each assessment layer
- Checks Level 1A class names and codes
- Suggests mappings for ambiguous values
- Calculates:
  - wetland area by class
  - buffer-only area by class
  - combined catchment area by class
- Prevents overlapping assessment areas from being counted twice
- Reports hectares to four decimal places
- Leaves zero values blank
- Copies each 19-column result row separately
- Optional CSV export

## Installation

1. Download the plugin ZIP from the Releases page.
2. In QGIS, open:
   `Plugins > Manage and Install Plugins > Install from ZIP`
3. Select the downloaded ZIP.
4. Enable `Level 1A Wetland Assessment`.

## Usage

1. Load classified wetland, buffer and catchment polygon layers in QGIS.
2. Open the plugin.
3. Select each layer and its land-cover class field.
4. Choose whether the catchment already includes the wetland and buffer.
5. Select `Scan and confirm classes`.
6. Resolve any ambiguous class values.
7. Select `Calculate hectares`.
8. Copy the Wetland, Buffer or Combined row into the Level 1A spreadsheet.

## Level 1A class order

1. WATER_NAT
2. DAM
3. NATURAL
4. SEMI_NAT
5. ORCH_VINE
6. SUGARCANE
7. CROP_IRRIG
8. CROP_NOIRR
9. CROP_SUBS
10. PLANT_INV
11. MINING_L
12. MINING_M
13. MINING_H
14. ERODED
15. INDUS_COMM
16. INFORMAL
17. RESIDENT_H
18. RESIDENT_L
19. OPENSPACE

## Known limitations

- The current release supports polygon vector data only.
- All layers require a valid projected CRS.
- Results depend on the accuracy of the supplied boundaries and classification.
- Ambiguous source classes require user confirmation.
- The plugin has not yet been submitted to the official QGIS plugin repository.

## Licence

GNU General Public License v2.0 or later.
