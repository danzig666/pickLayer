#  Copyright (C) 2021-2023 National Land Survey of Finland
#  (https://www.maanmittauslaitos.fi/en).
#
#
#  This file is part of PickLayer.
#
#  PickLayer is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.
#
#  PickLayer is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with PickLayer. If not, see <https://www.gnu.org/licenses/>.

import pytest
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsGeometry,
    QgsProject,
    QgsVectorLayer,
    QgsVectorLayerUtils,
)
from qgis.PyQt.QtWidgets import QApplication, QMenu

from pickLayer.core import picklayer
from pickLayer.core.picklayer import PickLayer


@pytest.fixture
def pick_layer(qgis_iface, qgis_new_project, mocker):
    canvas = qgis_iface.mapCanvas()
    original_crs = canvas.mapSettings().destinationCrs()
    canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:3067"))
    mocker.patch.object(PickLayer, "highlight")
    mocker.patch.object(picklayer, "MsgBar")
    yield PickLayer()
    # The canvas is shared by all the tests
    canvas.setDestinationCrs(original_crs)


@pytest.fixture
def opened_menus(mocker):
    """Texts of the opened context menus. No menu is really shown."""
    menus = []

    def fake_exec(menu, *args):
        menus.append([action.text() for action in menu.actions()])

    mocker.patch.object(QMenu, "exec", fake_exec)
    return menus


def create_layer(
    geometry_type: str, wkts: list[str], crs: str = "EPSG:3067"
) -> tuple[QgsVectorLayer, list[QgsFeature]]:
    layer = QgsVectorLayer(
        f"{geometry_type}?crs={crs}&field=id:integer&field=name:string&field=note:string",
        "layer",
        "memory",
    )
    features = [
        QgsVectorLayerUtils.createFeature(
            layer, QgsGeometry.fromWkt(wkt), {0: i, 1: f"name {i}"}
        )
        for i, wkt in enumerate(wkts)
    ]
    layer.dataProvider().addFeatures(features)
    QgsProject.instance().addMapLayer(layer)
    return layer, list(layer.getFeatures())


@pytest.mark.parametrize(
    argnames="wkt",
    argvalues=["MultiPoint ((1 2),(3 4))", "MultiPoint ((1 2))"],
    ids=["two-points", "one-point"],
)
def test_menu_opens_for_multipoint_feature(pick_layer, opened_menus, wkt):
    layer, (feature,) = create_layer("MultiPoint", [wkt])

    pick_layer.edit_feature(layer, feature)

    assert len(opened_menus) == 1
    assert ("X: 1.0" in opened_menus[0]) == (wkt == "MultiPoint ((1 2))")


def test_menu_opens_for_feature_without_geometry(pick_layer, opened_menus):
    layer, (feature,) = create_layer("Point", ["Point EMPTY"])
    feature.clearGeometry()

    pick_layer.edit_feature(layer, feature)

    assert len(opened_menus) == 1


@pytest.mark.parametrize(
    argnames=("geometry_type", "wkt"),
    argvalues=[
        ("LineString", "LineString (1 2, 30 40)"),
        ("Polygon", "Polygon ((1 2, 30 2, 30 40, 1 40, 1 2))"),
    ],
)
def test_menu_shows_east_and_west(pick_layer, opened_menus, geometry_type, wkt):
    layer, (feature,) = create_layer(geometry_type, [wkt])

    pick_layer.edit_feature(layer, feature)

    assert "East: 30.0" in opened_menus[0]
    assert "West: 1.0" in opened_menus[0]


@pytest.mark.parametrize(
    argnames=("field_index", "expected"), argvalues=[(0, "0"), (1, "name 0"), (2, "")]
)
def test_attribute_value_is_copied_to_clipboard(pick_layer, field_index, expected):
    layer, (feature,) = create_layer("Point", ["Point (1 2)"])
    pick_layer.selected_layer = layer
    pick_layer.selected_feature = feature
    menu = QMenu()
    pick_layer.populate_attributes_menu(menu)
    QApplication.clipboard().setText("previous")

    menu.actions()[field_index].trigger()

    assert QApplication.clipboard().text() == expected


def test_paste_geometry(pick_layer):
    layer, (feature,) = create_layer("Point", ["Point (1 2)"])
    layer.startEditing()
    pick_layer.selected_layer = layer
    pick_layer.selected_feature = feature
    pick_layer.clip_geom = QgsGeometry.fromWkt("Point (5 6)")

    pick_layer.paste_geom_func()

    assert layer.getFeature(feature.id()).geometry().asWkt() == "Point (5 6)"


def test_paste_attributes_matches_fields_by_name(pick_layer):
    layer, (feature,) = create_layer("Point", ["Point (1 2)"])
    layer.startEditing()
    pick_layer.selected_layer = layer
    pick_layer.selected_feature = feature
    pick_layer.clip_attrs_fieldnames = ["note", "unknown", "id"]
    pick_layer.clip_attrs_values = ["pasted", "skipped", "12"]

    pick_layer.paste_attrs_func()

    assert layer.getFeature(feature.id()).attributes() == [12, "name 0", "pasted"]


@pytest.mark.parametrize("function", ["clip_feature_func", "merge_feature_func"])
def test_feature_is_not_processed_with_itself(pick_layer, function):
    layer, features = create_layer(
        "Polygon",
        [
            "Polygon ((0 0, 9 0, 9 9, 0 9, 0 0))",
            "Polygon ((5 0, 15 0, 15 9, 5 9, 5 0))",
        ],
    )
    layer.startEditing()
    pick_layer.selected_layer = layer
    pick_layer.selected_feature = QgsFeature(features[0])
    getattr(pick_layer, function)()

    pick_layer.perform_spatial_function(layer, features[0])

    assert layer.featureCount() == 2
    assert layer.getFeature(features[0].id()).geometry().area() == pytest.approx(81)


def test_merge_is_undone_in_one_step(pick_layer):
    layer, features = create_layer(
        "Polygon",
        [
            "Polygon ((0 0, 9 0, 9 9, 0 9, 0 0))",
            "Polygon ((5 0, 15 0, 15 9, 5 9, 5 0))",
        ],
    )
    layer.startEditing()
    pick_layer.selected_layer = layer
    pick_layer.selected_feature = QgsFeature(features[0])
    pick_layer.merge_feature_func()

    pick_layer.perform_spatial_function(layer, features[1])
    assert layer.featureCount() == 1
    layer.undoStack().undo()

    assert layer.featureCount() == 2
    assert layer.getFeature(features[0].id()).geometry().area() == pytest.approx(81)


def test_spatial_function_uses_layer_crs(pick_layer):
    layer, (feature,) = create_layer(
        "Polygon", ["Polygon ((0 0, 100 0, 100 100, 0 100, 0 0))"], "EPSG:3857"
    )
    other_layer, (other,) = create_layer(
        "Polygon", ["Polygon ((0 0, 1 0, 1 1, 0 1, 0 0))"], "EPSG:4326"
    )
    layer.startEditing()
    pick_layer.selected_layer = layer
    pick_layer.selected_feature = feature
    pick_layer.merge_feature_func()

    pick_layer.perform_spatial_function(other_layer, other)

    box = layer.getFeature(feature.id()).geometry().boundingBox()
    assert box.xMaximum() == pytest.approx(111319.49, abs=0.1)
    assert other_layer.featureCount() == 1
