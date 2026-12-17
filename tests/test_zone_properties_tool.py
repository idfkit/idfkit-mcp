"""Tests for the get_zone_properties tool."""

from __future__ import annotations

import pytest
from fastmcp.exceptions import ToolError
from idfkit import new_document

from idfkit_mcp.models import GetZonePropertiesResult
from idfkit_mcp.state import ServerState, get_state
from tests.conftest import call_tool


class TestGetZoneProperties:
    async def test_no_model_raises(self, client: object) -> None:
        with pytest.raises(ToolError):
            await call_tool(client, "get_zone_properties")

    async def test_empty_model_no_zones(self, client: object, state_with_model: ServerState) -> None:
        result = await call_tool(client, "get_zone_properties", model=GetZonePropertiesResult)
        assert result.zone_count == 0
        assert result.zones == []

    async def test_all_zones(self, client: object, state_with_zones: ServerState) -> None:
        result = await call_tool(client, "get_zone_properties", model=GetZonePropertiesResult)
        assert result.zone_count == 2
        names = {z.name for z in result.zones}
        assert "Office" in names
        assert "Corridor" in names

    async def test_single_zone(self, client: object, state_with_zones: ServerState) -> None:
        result = await call_tool(client, "get_zone_properties", {"zone_name": "Office"}, GetZonePropertiesResult)
        assert result.zone_count == 1
        assert result.zones[0].name == "Office"

    async def test_unknown_zone_raises(self, client: object, state_with_zones: ServerState) -> None:
        with pytest.raises(ToolError):
            await call_tool(client, "get_zone_properties", {"zone_name": "Nonexistent"})

    async def test_zone_with_surface_has_geometry(self, client: object) -> None:
        state = get_state()
        doc = new_document()
        state.document = doc
        state.schema = doc.schema

        doc.add("Zone", "Room")
        # Add a simple floor surface with vertices so geometry can be computed
        doc.add(
            "BuildingSurface:Detailed",
            "Room_Floor",
            surface_type="Floor",
            construction_name="",
            zone_name="Room",
            outside_boundary_condition="Ground",
            sun_exposure="NoSun",
            wind_exposure="NoWind",
            number_of_vertices=4,
            vertices=[
                {"vertex_x_coordinate": 0.0, "vertex_y_coordinate": 0.0, "vertex_z_coordinate": 0.0},
                {"vertex_x_coordinate": 5.0, "vertex_y_coordinate": 0.0, "vertex_z_coordinate": 0.0},
                {"vertex_x_coordinate": 5.0, "vertex_y_coordinate": 5.0, "vertex_z_coordinate": 0.0},
                {"vertex_x_coordinate": 0.0, "vertex_y_coordinate": 5.0, "vertex_z_coordinate": 0.0},
            ],
            validate=False,
        )

        result = await call_tool(client, "get_zone_properties", {"zone_name": "Room"}, GetZonePropertiesResult)
        zone = result.zones[0]
        assert zone.surface_counts.floors == 1
        assert zone.floor_area_m2 is not None
        assert zone.floor_area_m2 > 0

    async def test_zone_without_surfaces_has_no_geometry(self, client: object) -> None:
        state = get_state()
        doc = new_document()
        state.document = doc
        state.schema = doc.schema
        doc.add("Zone", "EmptyRoom")

        result = await call_tool(client, "get_zone_properties", {"zone_name": "EmptyRoom"}, GetZonePropertiesResult)
        zone = result.zones[0]
        assert zone.floor_area_m2 is None
        assert zone.volume_m3 is None
        assert zone.height_m is None

    async def test_surface_type_counts(self, client: object, state_with_zones: ServerState) -> None:
        result = await call_tool(client, "get_zone_properties", {"zone_name": "Office"}, GetZonePropertiesResult)
        zone = result.zones[0]
        assert zone.surface_counts.walls == 1

    async def test_constructions_collected(self, client: object) -> None:
        state = get_state()
        doc = new_document()
        state.document = doc
        state.schema = doc.schema
        doc.add("Zone", "Room")
        doc.add(
            "BuildingSurface:Detailed",
            "Room_Wall",
            surface_type="Wall",
            construction_name="ExtWall",
            zone_name="Room",
            outside_boundary_condition="Outdoors",
            sun_exposure="SunExposed",
            wind_exposure="WindExposed",
            validate=False,
        )

        result = await call_tool(client, "get_zone_properties", {"zone_name": "Room"}, GetZonePropertiesResult)
        assert "ExtWall" in result.zones[0].constructions

    async def test_hvac_connections_named(self, client: object) -> None:
        # ZoneHVAC:EquipmentConnections has no Name field: the connection is
        # identified by the zone it serves.
        state = get_state()
        doc = new_document()
        state.document = doc
        state.schema = doc.schema
        doc.add("Zone", "Room")
        doc.add(
            "ZoneHVAC:EquipmentConnections",
            zone_name="Room",
            zone_conditioning_equipment_list_name="",
            zone_air_inlet_node_or_nodelist_name="",
            zone_air_exhaust_node_or_nodelist_name="",
            zone_air_node_name="",
            zone_return_air_node_or_nodelist_name="",
            validate=False,
        )

        result = await call_tool(client, "get_zone_properties", {"zone_name": "Room"}, GetZonePropertiesResult)
        assert result.zones[0].hvac_connections == ["Room"]

    async def test_windows_and_doors_counted_per_zone(self, client: object) -> None:
        state = get_state()
        doc = new_document()
        state.document = doc
        state.schema = doc.schema
        for zone, wall in (("Room", "Room_Wall"), ("Other", "Other_Wall")):
            doc.add("Zone", zone)
            doc.add(
                "BuildingSurface:Detailed",
                wall,
                surface_type="Wall",
                construction_name="",
                zone_name=zone,
                outside_boundary_condition="Outdoors",
                validate=False,
            )
        for name, host, kind in (
            ("Room_Win1", "Room_Wall", "Window"),
            ("Room_Win2", "ROOM_WALL", "Window"),
            ("Room_Door", "Room_Wall", "Door"),
            ("Other_Win", "Other_Wall", "Window"),
        ):
            doc.add(
                "FenestrationSurface:Detailed",
                name,
                surface_type=kind,
                construction_name="",
                building_surface_name=host,
                validate=False,
            )

        result = await call_tool(client, "get_zone_properties", {"zone_name": "Room"}, GetZonePropertiesResult)
        counts = result.zones[0].surface_counts
        assert counts.walls == 1
        assert counts.windows == 2
        assert counts.doors == 1

    async def test_blank_surface_types_count_as_other_and_window(self, client: object) -> None:
        """surface_type is required, so a blank one would raise on read; it counts as before."""
        state = get_state()
        doc = new_document()
        state.document = doc
        state.schema = doc.schema
        doc.add("Zone", "Room")
        doc.add("BuildingSurface:Detailed", "Typed", surface_type="WALL", zone_name="Room", validate=False)
        doc.add("BuildingSurface:Detailed", "Untyped", zone_name="Room", validate=False)
        doc.add(
            "FenestrationSurface:Detailed", "Door", surface_type="DOOR", building_surface_name="Typed", validate=False
        )
        doc.add("FenestrationSurface:Detailed", "Blank", building_surface_name="Typed", validate=False)

        result = await call_tool(client, "get_zone_properties", {"zone_name": "Room"}, GetZonePropertiesResult)
        counts = result.zones[0].surface_counts
        assert counts.walls == 1
        assert counts.other == 1
        assert counts.doors == 1
        assert counts.windows == 1


class TestSimplifiedGeometry:
    async def test_simplified_surfaces_are_counted(self, client: object) -> None:
        state = get_state()
        doc = new_document()
        state.document = doc
        state.schema = doc.schema
        doc.add("Zone", "Simple")
        doc.add("Wall:Exterior", "Simple_Wall", zone_name="Simple", construction_name="Ext Wall", validate=False)
        doc.add("Floor:GroundContact", "Simple_Floor", zone_name="Simple", construction_name="Slab", validate=False)
        doc.add("Roof", "Simple_Roof", zone_name="Simple", construction_name="Roof", validate=False)
        doc.add("Window", "Simple_Win", building_surface_name="Simple_Wall", construction_name="Glz", validate=False)
        doc.add("Door", "Simple_Door", building_surface_name="Simple_Wall", construction_name="Dr", validate=False)

        result = await call_tool(client, "get_zone_properties", {"zone_name": "Simple"}, GetZonePropertiesResult)
        zone = result.zones[0]
        counts = zone.surface_counts
        assert (counts.walls, counts.floors, counts.roofs, counts.windows, counts.doors) == (1, 1, 1, 1, 1)
        assert zone.constructions == ["Ext Wall", "Roof", "Slab"]

    async def test_interzone_surface_counts_for_its_own_zone_only(self, client: object) -> None:
        state = get_state()
        doc = new_document()
        state.document = doc
        state.schema = doc.schema
        doc.add("Zone", "A")
        doc.add("Zone", "B")
        doc.add(
            "Wall:Interzone",
            "A_to_B",
            zone_name="A",
            construction_name="Partition",
            outside_boundary_condition_object="B",
            validate=False,
        )

        result = await call_tool(client, "get_zone_properties", model=GetZonePropertiesResult)
        zones = {z.name: z for z in result.zones}
        assert zones["A"].surface_counts.walls == 1
        assert zones["B"].surface_counts.walls == 0
        assert zones["B"].constructions == []
