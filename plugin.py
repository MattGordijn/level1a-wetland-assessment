# -*- coding: utf-8 -*-
"""QGIS plugin for calculating Level 1A wetland assessment areas."""

from __future__ import print_function

import csv
import difflib

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QAction,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)
from qgis.core import (
    QgsCoordinateTransform,
    QgsGeometry,
    QgsProject,
    QgsUnitTypes,
    QgsVectorLayer,
    QgsWkbTypes,
)


# The order of this sequence is the required spreadsheet column order.
LAND_COVER_CLASSES = [
    ("Open Water – Natural", "WATER_NAT"),
    ("Open Water - Artificial", "DAM"),
    ("Natural / Minimally impacted", "NATURAL"),
    ("Semi-natural", "SEMI_NAT"),
    ("Orchards and vineyards", "ORCH_VINE"),
    ("Sugar cane", "SUGARCANE"),
    ("Commercial annual crops (irrigated)", "CROP_IRRIG"),
    ("Commercial annual crops (non-irrigated)", "CROP_NOIRR"),
    ("Subsistence crops", "CROP_SUBS"),
    ("Plantations and dense alien vegetation", "PLANT_INV"),
    ("Mining - low risk", "MINING_L"),
    ("Mining - medium risk", "MINING_M"),
    ("Mining - high risk", "MINING_H"),
    ("Eroded areas (& heavily degraded land)", "ERODED"),
    ("Urban Industrial/Commercial", "INDUS_COMM"),
    ("Urban Informal", "INFORMAL"),
    ("Urban Residential – high density", "RESIDENT_H"),
    ("Urban Residential – low density", "RESIDENT_L"),
    ("Urban Open Space", "OPENSPACE"),
]

# Kept as an alias so the refactor does not alter references unexpectedly.
CLASSES = LAND_COVER_CLASSES


class Level1APlugin(object):
    """Register and launch the Level 1A assessment dialog."""

    MENU_NAME = "Level 1A Wetland Assessment"

    def __init__(self, iface):
        self.iface = iface
        self.action = None
        self.dialog = None

    def initGui(self):
        """Add the plugin action to the QGIS toolbar and Vector menu."""
        self.action = QAction(self.MENU_NAME, self.iface.mainWindow())
        self.action.triggered.connect(self.run)

        self.iface.addPluginToVectorMenu(self.MENU_NAME, self.action)
        self.iface.addToolBarIcon(self.action)

    def unload(self):
        """Remove the plugin action from QGIS."""
        self.iface.removePluginVectorMenu(self.MENU_NAME, self.action)
        self.iface.removeToolBarIcon(self.action)

    def run(self):
        """Open the assessment dialog."""
        self.dialog = AssessmentDialog(self.iface)
        self.dialog.show()
        self.dialog.raise_()


class AssessmentDialog(QDialog):
    """Collect inputs, validate classes, and calculate the hectare totals."""

    MAPPING_KEY_SEPARATOR = "\x1f"
    OUTPUT_ROW_NAMES = ["Wetland", "Buffer only", "Combined"]

    def __init__(self, iface):
        super(AssessmentDialog, self).__init__(iface.mainWindow())

        self.iface = iface
        self.mapping = {}
        self.last_rows = None
        self.row_values = []

        self.setWindowTitle("Level 1A Wetland Assessment")
        self.resize(1180, 780)

        root_layout = QVBoxLayout(self)
        self._build_input_panel(root_layout)
        self._build_action_buttons(root_layout)
        self._build_output_tables(root_layout)
        self._connect_signals()
        self.refresh_layers()

    # ------------------------------------------------------------------
    # Interface setup
    # ------------------------------------------------------------------

    def _build_input_panel(self, root_layout):
        input_group = QGroupBox("Assessment layers")
        input_layout = QVBoxLayout(input_group)

        self.wetland_layer_combo = QComboBox()
        self.wetland_field_combo = QComboBox()
        self.buffer_layer_combo = QComboBox()
        self.buffer_field_combo = QComboBox()
        self.catchment_layer_combo = QComboBox()
        self.catchment_field_combo = QComboBox()

        # Original short variable names retained as aliases for compatibility.
        self.wet = self.wetland_layer_combo
        self.wet_field = self.wetland_field_combo
        self.buf = self.buffer_layer_combo
        self.buf_field = self.buffer_field_combo
        self.cat = self.catchment_layer_combo
        self.cat_field = self.catchment_field_combo

        self.add_layer_row(
            input_layout,
            "Wetland",
            self.wetland_layer_combo,
            self.wetland_field_combo,
        )
        self.add_layer_row(
            input_layout,
            "Buffer",
            self.buffer_layer_combo,
            self.buffer_field_combo,
        )
        self.add_layer_row(
            input_layout,
            "Catchment",
            self.catchment_layer_combo,
            self.catchment_field_combo,
        )

        self.catch_inclusive = QCheckBox(
            "Catchment includes wetland and buffer"
        )
        self.catch_inclusive.setChecked(True)
        input_layout.addWidget(self.catch_inclusive)
        root_layout.addWidget(input_group)

        note = QLabel(
            "Each selected layer must contain classified land-cover polygons. "
            "Choose the field containing the Level 1A class for that layer."
        )
        note.setWordWrap(True)
        root_layout.addWidget(note)

    def _build_action_buttons(self, root_layout):
        button_layout = QHBoxLayout()

        self.scanbtn = QPushButton("1. Scan and confirm classes")
        self.calcbtn = QPushButton("2. Calculate hectares")
        self.copy_wetbtn = QPushButton("Copy Wetland row")
        self.copy_bufbtn = QPushButton("Copy Buffer row")
        self.copy_combbtn = QPushButton("Copy Combined row")
        self.csvbtn = QPushButton("Export CSV")

        self.calcbtn.setEnabled(False)
        self.copy_wetbtn.setEnabled(False)
        self.copy_bufbtn.setEnabled(False)
        self.copy_combbtn.setEnabled(False)
        self.csvbtn.setEnabled(False)

        buttons = (
            self.scanbtn,
            self.calcbtn,
            self.copy_wetbtn,
            self.copy_bufbtn,
            self.copy_combbtn,
            self.csvbtn,
        )
        for button in buttons:
            button_layout.addWidget(button)

        root_layout.addLayout(button_layout)

        self.progress = QProgressBar()
        root_layout.addWidget(self.progress)

    def _build_output_tables(self, root_layout):
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            [
                "Layer",
                "Source value",
                "Suggested class",
                "Confirmed class",
                "Status",
            ]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)

        self.results = QTableWidget(3, len(LAND_COVER_CLASSES))
        self.results.setVerticalHeaderLabels(self.OUTPUT_ROW_NAMES)
        self.results.setHorizontalHeaderLabels(
            [code for description, code in LAND_COVER_CLASSES]
        )

        self.splitter = QSplitter(Qt.Vertical)
        self.splitter.addWidget(self.table)
        self.splitter.addWidget(self.results)
        self.splitter.setSizes([390, 190])
        root_layout.addWidget(self.splitter, 1)

    def _connect_signals(self):
        self.wetland_layer_combo.currentIndexChanged.connect(
            lambda: self.fill_fields(
                self.wetland_layer_combo,
                self.wetland_field_combo,
            )
        )
        self.buffer_layer_combo.currentIndexChanged.connect(
            lambda: self.fill_fields(
                self.buffer_layer_combo,
                self.buffer_field_combo,
            )
        )
        self.catchment_layer_combo.currentIndexChanged.connect(
            lambda: self.fill_fields(
                self.catchment_layer_combo,
                self.catchment_field_combo,
            )
        )

        self.scanbtn.clicked.connect(self.scan)
        self.calcbtn.clicked.connect(self.calculate)
        self.copy_wetbtn.clicked.connect(lambda: self.copy_row(0))
        self.copy_bufbtn.clicked.connect(lambda: self.copy_row(1))
        self.copy_combbtn.clicked.connect(lambda: self.copy_row(2))
        self.csvbtn.clicked.connect(self.export_csv)

    def add_layer_row(self, layout, label, layer_combo, field_combo):
        """Add one assessment-layer selector and its class-field selector."""
        row_layout = QHBoxLayout()
        row_layout.addWidget(QLabel(label + " layer"), 1)
        row_layout.addWidget(layer_combo, 3)
        row_layout.addWidget(QLabel("Class field"), 1)
        row_layout.addWidget(field_combo, 2)
        layout.addLayout(row_layout)

    # ------------------------------------------------------------------
    # Layer and field selection
    # ------------------------------------------------------------------

    @staticmethod
    def layer(combo):
        """Return the QGIS layer selected in a combo box."""
        return QgsProject.instance().mapLayer(combo.currentData())

    def refresh_layers(self):
        """Populate the selectors with valid polygon vector layers."""
        polygon_layers = [
            layer
            for layer in QgsProject.instance().mapLayers().values()
            if isinstance(layer, QgsVectorLayer)
            and layer.isValid()
            and QgsWkbTypes.geometryType(layer.wkbType())
            == QgsWkbTypes.PolygonGeometry
        ]

        layer_combos = (
            self.wetland_layer_combo,
            self.buffer_layer_combo,
            self.catchment_layer_combo,
        )
        for combo in layer_combos:
            combo.clear()
            for layer in polygon_layers:
                combo.addItem(layer.name(), layer.id())

        self.fill_fields(self.wetland_layer_combo, self.wetland_field_combo)
        self.fill_fields(self.buffer_layer_combo, self.buffer_field_combo)
        self.fill_fields(self.catchment_layer_combo, self.catchment_field_combo)

    def fill_fields(self, layer_combo, field_combo):
        """Populate a field selector from the currently selected layer."""
        previous_field = field_combo.currentText()
        field_combo.clear()
        selected_layer = self.layer(layer_combo)

        if selected_layer:
            for field in selected_layer.fields():
                field_combo.addItem(field.name())

            previous_index = field_combo.findText(previous_field)
            if previous_index >= 0:
                field_combo.setCurrentIndex(previous_index)

        self.calcbtn.setEnabled(False)

    def sources(self):
        """Return the three assessment sources in calculation order."""
        return [
            (
                "Wetland",
                self.layer(self.wetland_layer_combo),
                self.wetland_field_combo.currentText(),
            ),
            (
                "Buffer",
                self.layer(self.buffer_layer_combo),
                self.buffer_field_combo.currentText(),
            ),
            (
                "Catchment",
                self.layer(self.catchment_layer_combo),
                self.catchment_field_combo.currentText(),
            ),
        ]

    # ------------------------------------------------------------------
    # Validation and class matching
    # ------------------------------------------------------------------

    @staticmethod
    def fail(title, error):
        """Display a named plugin error."""
        QMessageBox.critical(None, title, str(error))

    @staticmethod
    def check_layer(name, layer, field_name):
        """Validate one classified polygon layer and its selected field."""
        if layer is None or not layer.isValid():
            raise ValueError("%s layer is missing or invalid." % name)

        if not layer.crs().isValid():
            raise ValueError("%s layer has no valid CRS." % name)

        if layer.crs().isGeographic():
            crs_name = layer.crs().authid() or layer.crs().description()
            raise ValueError(
                "%s layer uses a geographic CRS (%s). "
                "Reproject it to a projected CRS." % (name, crs_name)
            )

        if not field_name or layer.fields().indexFromName(field_name) < 0:
            raise ValueError("%s class field is missing or invalid." % name)

    @staticmethod
    def normalize(value):
        """Normalize a class label for exact and fuzzy comparison."""
        text = str(value).upper().replace("–", "-")
        return "".join(character for character in text if character.isalnum())

    def suggest(self, value):
        """Suggest a Level 1A code when the match is sufficiently clear."""
        normalized_value = self.normalize(value)

        exact_matches = {
            self.normalize(code): code
            for description, code in LAND_COVER_CLASSES
        }
        exact_matches.update(
            {
                self.normalize(description): code
                for description, code in LAND_COVER_CLASSES
            }
        )

        if normalized_value in exact_matches:
            return exact_matches[normalized_value]

        scores = []
        for description, code in LAND_COVER_CLASSES:
            code_score = difflib.SequenceMatcher(
                None,
                normalized_value,
                self.normalize(code),
            ).ratio()
            description_score = difflib.SequenceMatcher(
                None,
                normalized_value,
                self.normalize(description),
            ).ratio()
            scores.append((max(code_score, description_score), code))

        scores.sort(reverse=True)
        best_score, best_code = scores[0]
        second_best_score = scores[1][0] if len(scores) > 1 else 0.0

        clear_match = (
            best_score >= 0.82
            and best_score - second_best_score >= 0.12
        )
        return best_code if clear_match else None

    @staticmethod
    def mapping_key(layer_name, source_value):
        """Create a stable key for one layer/value mapping."""
        return "%s%s%s" % (
            layer_name,
            AssessmentDialog.MAPPING_KEY_SEPARATOR,
            source_value,
        )

    def scan(self):
        """Scan unique source values and build the confirmation table."""
        try:
            sources = self.sources()
            for name, layer, field_name in sources:
                self.check_layer(name, layer, field_name)

            rows = []
            for name, layer, field_name in sources:
                unique_values = sorted(
                    {feature[field_name] for feature in layer.getFeatures()},
                    key=lambda value: str(value),
                )
                rows.extend((name, value) for value in unique_values)

            self.row_values = rows
            self.table.setRowCount(len(rows))

            choices = ["— Select —"]
            choices.extend(
                "%s [%s]" % (description, code)
                for description, code in LAND_COVER_CLASSES
            )
            choices.append("IGNORE / NoData")

            class_codes = [code for description, code in LAND_COVER_CLASSES]

            for row_index, (layer_name, source_value) in enumerate(rows):
                suggestion = self.suggest(source_value)

                self.table.setItem(
                    row_index,
                    0,
                    QTableWidgetItem(layer_name),
                )
                self.table.setItem(
                    row_index,
                    1,
                    QTableWidgetItem(str(source_value)),
                )
                self.table.setItem(
                    row_index,
                    2,
                    QTableWidgetItem(suggestion or "Ambiguous"),
                )

                confirmation_combo = QComboBox()
                confirmation_combo.addItems(choices)
                confirmation_combo.setProperty(
                    "map_key",
                    self.mapping_key(layer_name, source_value),
                )

                if suggestion:
                    confirmation_combo.setCurrentIndex(
                        class_codes.index(suggestion) + 1
                    )

                confirmation_combo.currentIndexChanged.connect(
                    self.mapping_changed
                )
                self.table.setCellWidget(
                    row_index,
                    3,
                    confirmation_combo,
                )
                self.table.setItem(
                    row_index,
                    4,
                    QTableWidgetItem(
                        "Confirmed" if suggestion else "Needs selection"
                    ),
                )

            self.progress.setValue(100)
            self.mapping_changed()

        except Exception as error:
            self.fail("Class scan failed", error)

    def mapping_changed(self):
        """Rebuild the confirmed class map and enable calculation if complete."""
        all_values_confirmed = self.table.rowCount() > 0
        self.mapping = {}

        for row_index in range(self.table.rowCount()):
            confirmation_combo = self.table.cellWidget(row_index, 3)
            selected_index = confirmation_combo.currentIndex()
            key = confirmation_combo.property("map_key")

            if selected_index == 0:
                all_values_confirmed = False
                status = "Needs selection"
            elif selected_index == confirmation_combo.count() - 1:
                self.mapping[key] = None
                status = "Ignored"
            else:
                self.mapping[key] = LAND_COVER_CLASSES[selected_index - 1][1]
                status = "Confirmed"

            self.table.item(row_index, 4).setText(status)

        self.calcbtn.setEnabled(all_values_confirmed)

    # ------------------------------------------------------------------
    # Geometry preparation and area calculations
    # ------------------------------------------------------------------

    @staticmethod
    def repaired_features(layer_name, layer, target_crs):
        """Transform, validate, and repair the features from one layer."""
        coordinate_transform = None
        if layer.crs() != target_crs:
            coordinate_transform = QgsCoordinateTransform(
                layer.crs(),
                target_crs,
                QgsProject.instance(),
            )

        prepared_features = []
        for feature in layer.getFeatures():
            geometry = QgsGeometry(feature.geometry())

            if coordinate_transform:
                geometry.transform(coordinate_transform)

            if geometry.isEmpty():
                continue

            if not geometry.isGeosValid():
                try:
                    geometry = geometry.makeValid()
                except Exception:
                    geometry = geometry.buffer(0, 8)

            if geometry.isEmpty() or not geometry.isGeosValid():
                raise ValueError(
                    "%s feature %s could not be repaired."
                    % (layer_name, feature.id())
                )

            prepared_features.append((feature, geometry))

        if not prepared_features:
            raise ValueError(
                "%s contains no usable polygons." % layer_name
            )

        return prepared_features

    def totals(
        self,
        layer_name,
        prepared_features,
        field_name,
        assessment_mask,
        metres_per_map_unit,
    ):
        """Calculate hectares by confirmed class inside an assessment mask."""
        hectares_by_class = {
            code: 0.0 for description, code in LAND_COVER_CLASSES
        }
        square_metres_per_map_unit = metres_per_map_unit ** 2

        for feature, geometry in prepared_features:
            source_value = feature[field_name]
            confirmed_code = self.mapping.get(
                self.mapping_key(layer_name, source_value)
            )

            if confirmed_code is None:
                continue

            clipped_geometry = geometry.intersection(assessment_mask)
            if clipped_geometry.isEmpty():
                continue

            square_metres = (
                clipped_geometry.area() * square_metres_per_map_unit
            )
            hectares_by_class[confirmed_code] += square_metres / 10000.0

        return [
            hectares_by_class[code]
            for description, code in LAND_COVER_CLASSES
        ]

    def calculate(self):
        """Prepare geometries and calculate the three spreadsheet rows."""
        try:
            sources = self.sources()
            for name, layer, field_name in sources:
                self.check_layer(name, layer, field_name)

            target_crs = sources[0][1].crs()
            metres_per_map_unit = QgsUnitTypes.fromUnitToUnitFactor(
                target_crs.mapUnits(),
                QgsUnitTypes.DistanceMeters,
            )

            prepared_by_layer = {}
            union_by_layer = {}

            for name, layer, field_name in sources:
                prepared_features = self.repaired_features(
                    name,
                    layer,
                    target_crs,
                )
                prepared_by_layer[name] = prepared_features
                union_by_layer[name] = QgsGeometry.unaryUnion(
                    [geometry for feature, geometry in prepared_features]
                )

            wetland_mask = union_by_layer["Wetland"]
            buffer_only_mask = union_by_layer["Buffer"].difference(
                wetland_mask
            )

            wetland_row = self.totals(
                "Wetland",
                prepared_by_layer["Wetland"],
                sources[0][2],
                wetland_mask,
                metres_per_map_unit,
            )
            buffer_row = self.totals(
                "Buffer",
                prepared_by_layer["Buffer"],
                sources[1][2],
                buffer_only_mask,
                metres_per_map_unit,
            )

            if self.catch_inclusive.isChecked():
                combined_row = self.totals(
                    "Catchment",
                    prepared_by_layer["Catchment"],
                    sources[2][2],
                    union_by_layer["Catchment"],
                    metres_per_map_unit,
                )
            else:
                wetland_and_buffer = QgsGeometry.unaryUnion(
                    [wetland_mask, union_by_layer["Buffer"]]
                )
                catchment_only_mask = union_by_layer["Catchment"].difference(
                    wetland_and_buffer
                )
                catchment_row = self.totals(
                    "Catchment",
                    prepared_by_layer["Catchment"],
                    sources[2][2],
                    catchment_only_mask,
                    metres_per_map_unit,
                )
                combined_row = [
                    wetland_row[index]
                    + buffer_row[index]
                    + catchment_row[index]
                    for index in range(len(LAND_COVER_CLASSES))
                ]

            self.last_rows = [wetland_row, buffer_row, combined_row]
            self._display_results()
            self.progress.setValue(100)

        except Exception as error:
            self.fail("Calculation failed", error)

    def _display_results(self):
        """Write formatted results to the table and enable output controls."""
        for row_index, values in enumerate(self.last_rows):
            for column_index, value in enumerate(values):
                self.results.setItem(
                    row_index,
                    column_index,
                    QTableWidgetItem(self.format_value(value)),
                )

        output_buttons = (
            self.copy_wetbtn,
            self.copy_bufbtn,
            self.copy_combbtn,
            self.csvbtn,
        )
        for button in output_buttons:
            button.setEnabled(True)

    # ------------------------------------------------------------------
    # Clipboard and file output
    # ------------------------------------------------------------------

    @staticmethod
    def format_value(value):
        """Format hectares to four decimals and leave rounded zero blank."""
        if round(float(value), 4) == 0:
            return ""
        return "%.4f" % value

    def copy_row(self, row_index):
        """Copy one 19-column result row as tab-separated text."""
        row_text = "\t".join(
            self.format_value(value)
            for value in self.last_rows[row_index]
        )
        QApplication.clipboard().setText(row_text)

    def export_csv(self):
        """Export all three result rows to a CSV file."""
        path = QFileDialog.getSaveFileName(
            self,
            "Export results",
            "",
            "CSV files (*.csv)",
        )[0]

        if not path:
            return

        if not path.lower().endswith(".csv"):
            path += ".csv"

        with open(path, "w", newline="") as csv_file:
            writer = csv.writer(csv_file)
            writer.writerow(
                ["Area"]
                + [code for description, code in LAND_COVER_CLASSES]
            )

            for row_name, values in zip(
                self.OUTPUT_ROW_NAMES,
                self.last_rows,
            ):
                writer.writerow(
                    [row_name]
                    + [self.format_value(value) for value in values]
                )
