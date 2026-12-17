from core.labs.features.equipment.surface_geometry import (
    dimensions_source,
    equipment_footprint,
    equipment_height_mm,
    fits_surface,
    model_dimensions,
    model_dimensions_from_row,
    overlap_warnings,
    resolve_surfaces,
)


def test_surface_precedence_uses_complete_pairs_and_locates_shelves_at_back():
    fallback = resolve_surfaces(None, None, 0, 1800, None, default_mm=(1400, 600))[0]
    assert (fallback["source"], fallback["width_mm"], fallback["depth_mm"]) == ("default", 1400, 600)
    assert resolve_surfaces(None, None, 0, 1800, 750)[0]["source"] == "station_slot"
    base, shelf = resolve_surfaces(1500, 750, 1, 1800, 550)
    assert base["width_mm"] == 1500 and base["source"] == "bench"
    assert shelf["origin_y_mm"] + shelf["depth_mm"] == base["depth_mm"]
    assert shelf["depth_mm"] == 262 and shelf["height_mm"] == 300


def test_footprint_fallback_requires_both_positive_dimensions():
    for dimensions in (None, [], {"width_mm": 22}, {"width_mm": "40", "length_mm": 20}):
        assert equipment_footprint(dimensions) == {"width": 160, "depth": 100}
    assert equipment_footprint({"width_mm": 120, "length_mm": 42}) == {"width": 120, "depth": 42}


def test_missing_dimensions_fall_back_to_the_category_typical_size():
    assert equipment_footprint({}, "Computing") == {"width": 180, "depth": 360}
    assert equipment_height_mm({}, "Computing") == 350.0
    # Recorded dimensions always win over the category default.
    recorded = {"width_mm": 120, "length_mm": 42, "height_mm": 30}
    assert equipment_footprint(recorded, "Computing") == {"width": 120, "depth": 42}
    assert equipment_height_mm(recorded, "Computing") == 30.0
    # Unknown or absent categories keep the generic default and an unknown height.
    for category in (None, "Other", "Mechanical"):
        assert equipment_footprint({}, category) == {"width": 160, "depth": 100}
        assert equipment_height_mm({}, category) is None


def test_rotated_footprint_at_edge():
    surface = resolve_surfaces(None, None, 0)[0]
    footprint = {"width": 400, "depth": 50}
    for angle, expected in ((0, False), (90, True), (45, False)):
        assert fits_surface(surface, footprint, {"x_mm": 25, "y_mm": 300, "rotation_deg": angle}) is expected


def test_overlap_excludes_touching_edges_other_levels_and_auto_positions():
    def device(pk, x, level=0):
        return {
            "equipment_id": pk,
            "position": {"x_mm": x, "y_mm": 50, "level": level, "rotation_deg": 90},
            "footprint_mm": {"width": 100, "depth": 50},
        }

    assert overlap_warnings([device(1, 25), device(2, 75), device(3, 25, 1), {"position": None}]) == []
    assert overlap_warnings([device(1, 25), device(2, 74)]) == [{"code": "overlap", "equipment_ids": [1, 2]}]


def test_dimension_source_says_whether_the_size_is_recorded_or_estimated():
    assert dimensions_source({"width_mm": 120, "length_mm": 42}, "Computing") == "recorded"
    assert dimensions_source({"width_mm": 120}, "Computing") == "category_typical"
    assert dimensions_source({}, "Mechanical") == "default"
    assert dimensions_source(None, None) == "default"


def test_a_product_models_published_size_comes_before_the_category_estimate():
    class Model:
        width_mm, depth_mm, height_mm = 117, 112, 54

    model = model_dimensions(Model())
    assert equipment_footprint({}, "Computing", model) == {"width": 117, "depth": 112}
    assert equipment_height_mm({}, "Computing", model) == 54.0
    assert dimensions_source({}, "Computing", model) == "product_model"
    # The asset's own recorded size still wins.
    recorded = {"width_mm": 200, "length_mm": 300, "height_mm": 40}
    assert equipment_footprint(recorded, "Computing", model) == {"width": 200, "depth": 300}
    assert equipment_height_mm(recorded, "Computing", model) == 40.0
    assert dimensions_source(recorded, "Computing", model) == "recorded"

    class Unsized:
        width_mm, depth_mm, height_mm = None, None, 54

    assert model_dimensions(Unsized()) is None
    assert model_dimensions(None) is None
    assert dimensions_source({}, "Computing", model_dimensions(Unsized())) == "category_typical"


def test_mapping_rows_read_the_product_models_size():
    row = {"product_model__width_mm": 117, "product_model__depth_mm": 112, "product_model__height_mm": 54}
    assert model_dimensions_from_row(row) == {"width_mm": 117, "length_mm": 112, "height_mm": 54}
    assert model_dimensions_from_row({"product_model__width_mm": None}) is None
