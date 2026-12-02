"""``IDFKIT_MCP_MODEL_GRAPH=off`` serves the server as it was before the model knowledge graph feature.

The switch exists so that the evaluation's two arms run one checkout and differ only by the feature
(``eval/baseline.toml``, ``idfkit_mcp.feature``). Each test compares a server built with the switch
off against the same server built with it on, in one process: the variable is read when a server is
built, never at import.
"""

from __future__ import annotations

import gzip
import json
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client
from fastmcp.client.transports import FastMCPTransport
from fastmcp.exceptions import ToolError

from idfkit_mcp import feature
from idfkit_mcp.models import ModelIntegrityResult
from idfkit_mcp.server import create_server
from tests.conftest import call_tool, read_resource_json
from tests.linked_runs import install_run

FIVE_ZONE_GZ = Path(__file__).parent / "fixtures" / "5ZoneAirCooled.idf.gz"
RESULTS = "idfkit://simulation/results"

FEATURE_TOOLS = {"trace_hvac", "get_hvac_topology", "rename_node", "get_object_neighbourhood", "get_object_results"}
FEATURE_TEMPLATES = {"idfkit://model/hvac/{loop}", "idfkit://simulation/objects/{object_type}/{name}"}


@pytest.fixture()
async def on() -> AsyncIterator[Client[FastMCPTransport]]:
    async with Client(transport=create_server(model_graph=True)) as client:
        yield client


@pytest.fixture()
async def off() -> AsyncIterator[Client[FastMCPTransport]]:
    async with Client(transport=create_server(model_graph=False)) as client:
        yield client


def _listed(tools: list[Any]) -> dict[str, dict[str, Any]]:
    return {tool.name: tool.model_dump(mode="json") for tool in tools}


async def _load_five_zone(client: Client[FastMCPTransport], directory: Path) -> None:
    target = directory / "5ZoneAirCooled.idf"
    with gzip.open(FIVE_ZONE_GZ, "rb") as src, target.open("wb") as dst:
        shutil.copyfileobj(src, dst)
    await client.call_tool("load_model", {"file_path": str(target)})


async def _break_a_node_connection(client: Client[FastMCPTransport]) -> None:
    await client.call_tool(
        "update_object",
        {
            "object_type": "Coil:Cooling:Water",
            "name": "Main Cooling Coil 1",
            "fields": {"air_outlet_node_name": "TYPO NODE"},
        },
    )


class TestReadingTheSwitch:
    @pytest.mark.parametrize("value", ["", "on", "ON", " on "])
    def test_on(self, value: str) -> None:
        assert feature.read_switch({feature.ENV_VAR: value}) is True

    def test_unset_is_on(self) -> None:
        assert feature.read_switch({}) is True

    @pytest.mark.parametrize("value", ["off", "OFF", " off\n"])
    def test_off(self, value: str) -> None:
        assert feature.read_switch({feature.ENV_VAR: value}) is False

    @pytest.mark.parametrize("value", ["0", "false", "no", "of"])
    def test_any_other_value_is_refused(self, value: str) -> None:
        with pytest.raises(ValueError, match="IDFKIT_MCP_MODEL_GRAPH"):
            feature.read_switch({feature.ENV_VAR: value})

    async def test_the_variable_is_read_when_the_server_is_built(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(feature.ENV_VAR, "off")
        server = create_server()
        monkeypatch.setenv(feature.ENV_VAR, "on")  # changing it afterwards changes nothing
        async with Client(transport=server) as client:
            assert not FEATURE_TOOLS & {tool.name for tool in await client.list_tools()}
        async with Client(transport=create_server()) as client:
            assert {tool.name for tool in await client.list_tools()} >= FEATURE_TOOLS

    def test_the_feature_reads_as_on_outside_a_request(self) -> None:
        create_server(model_graph=False)
        assert feature.model_graph_enabled() is True


class TestListing:
    async def test_off_lists_the_on_tools_minus_exactly_the_feature_tools(
        self, on: Client[FastMCPTransport], off: Client[FastMCPTransport]
    ) -> None:
        with_feature = _listed(await on.list_tools())
        without = _listed(await off.list_tools())

        assert set(feature.FEATURE_TOOLS) == FEATURE_TOOLS
        assert set(with_feature) - set(without) == FEATURE_TOOLS
        assert set(without) == set(with_feature) - FEATURE_TOOLS
        # Two existing tools list differently, and in nothing but what the feature changed.
        changed = {
            name: sorted(key for key in without[name] if without[name][key] != with_feature[name][key])
            for name in without
            if without[name] != with_feature[name]
        }
        assert changed == {"check_model_integrity": ["description"], "analyze_peak_loads": ["outputSchema"]}

    async def test_off_describes_six_integrity_checks(
        self, on: Client[FastMCPTransport], off: Client[FastMCPTransport]
    ) -> None:
        without = _listed(await off.list_tools())["check_model_integrity"]["description"]
        with_feature = _listed(await on.list_tools())["check_model_integrity"]["description"]

        assert "Runs six checks" in without
        assert "hvac_topology" not in without
        assert "T010" not in without
        assert "Runs seven checks" in with_feature
        assert "hvac_topology" in with_feature

    async def test_off_lists_the_peak_load_schema_without_the_feature_fields(
        self, on: Client[FastMCPTransport], off: Client[FastMCPTransport]
    ) -> None:
        without = _listed(await off.list_tools())["analyze_peak_loads"]["outputSchema"]
        with_feature = _listed(await on.list_tools())["analyze_peak_loads"]["outputSchema"]

        assert "flag_details" in with_feature["properties"]
        assert "flag_details" not in without["properties"]
        text = json.dumps(without)
        assert "affected_objects" not in text
        assert "$ref" not in text  # listed dereferenced, as FastMCP lists every schema
        zone_row = without["properties"]["cooling"]["properties"]["zones"]["items"]["properties"]
        assert "object" not in zone_row
        assert "zone_name" in zone_row
        assert set(without["properties"]) == set(with_feature["properties"]) - {"flag_details"}

    async def test_off_lists_no_feature_resource(
        self, on: Client[FastMCPTransport], off: Client[FastMCPTransport]
    ) -> None:
        with_feature = {t.uriTemplate for t in await on.list_resource_templates()}
        without = {t.uriTemplate for t in await off.list_resource_templates()}

        assert set(feature.FEATURE_RESOURCE_TEMPLATES) == FEATURE_TEMPLATES
        assert with_feature >= FEATURE_TEMPLATES
        assert without == with_feature - FEATURE_TEMPLATES
        assert {str(r.uri) for r in await off.list_resources()} == {str(r.uri) for r in await on.list_resources()}

    async def test_off_instructions_name_nothing_of_the_feature(
        self, on: Client[FastMCPTransport], off: Client[FastMCPTransport]
    ) -> None:
        with_feature = on.initialize_result.instructions or ""
        without = off.initialize_result.instructions or ""

        assert "idfkit://simulation/objects/" in with_feature
        for name in (*FEATURE_TOOLS, "idfkit://simulation/objects/", "idfkit://model/hvac/"):
            assert name not in without
        dropped = [line for line in with_feature.splitlines() if line not in without.splitlines()]
        assert len(dropped) == 1
        assert without == "".join(
            line for line in with_feature.splitlines(keepends=True) if line.strip() != dropped[0].strip()
        )


class TestFeatureComponentsAreGone:
    @pytest.mark.parametrize("name", sorted(FEATURE_TOOLS))
    async def test_a_feature_tool_is_unknown_when_off(
        self, off: Client[FastMCPTransport], tmp_path: Path, name: str
    ) -> None:
        await _load_five_zone(off, tmp_path)
        with pytest.raises(ToolError, match="Unknown tool") as feature_tool:
            await off.call_tool(name, {})
        with pytest.raises(ToolError, match="Unknown tool") as no_such_tool:
            await off.call_tool("no_such_tool", {})
        assert str(feature_tool.value).replace(name, "X") == str(no_such_tool.value).replace("no_such_tool", "X")

    async def test_the_feature_tools_answer_when_on(self, on: Client[FastMCPTransport], tmp_path: Path) -> None:
        await _load_five_zone(on, tmp_path)
        topology = await call_tool(on, "get_hvac_topology")
        assert isinstance(topology, dict)
        assert topology["total"] > 0

    @pytest.mark.parametrize("uri", ["idfkit://simulation/objects/Zone/SPACE1-1", "idfkit://model/hvac/VAV%20Sys%201"])
    async def test_a_feature_resource_cannot_be_read_when_off(
        self, on: Client[FastMCPTransport], off: Client[FastMCPTransport], tmp_path: Path, uri: str
    ) -> None:
        install_run("5ZoneAirCooled", tmp_path)
        assert await read_resource_json(on, uri)
        with pytest.raises(Exception, match="Unknown resource"):
            await off.read_resource(uri)


class TestIntegrity:
    async def test_off_reports_no_topology_issue_for_a_broken_node_connection(
        self, off: Client[FastMCPTransport], tmp_path: Path
    ) -> None:
        await _load_five_zone(off, tmp_path)
        await _break_a_node_connection(off)
        result = await call_tool(off, "check_model_integrity", model=ModelIntegrityResult)

        assert isinstance(result, ModelIntegrityResult)
        assert "hvac_topology" not in result.checks_run
        assert len(result.checks_run) == 6
        assert not [issue for issue in result.issues if issue.category == "hvac_topology"]
        assert not [issue for issue in result.issues if "TYPO NODE" in issue.message]

    async def test_on_reports_it(self, on: Client[FastMCPTransport], tmp_path: Path) -> None:
        await _load_five_zone(on, tmp_path)
        await _break_a_node_connection(on)
        result = await call_tool(on, "check_model_integrity", model=ModelIntegrityResult)

        assert isinstance(result, ModelIntegrityResult)
        assert result.checks_run[-1] == "hvac_topology"
        assert len(result.checks_run) == 7
        topology = [issue for issue in result.issues if issue.category == "hvac_topology"]
        assert any(issue.message.startswith("[T010]") and "TYPO NODE" in issue.message for issue in topology)

    async def test_the_other_checks_answer_the_same(
        self, on: Client[FastMCPTransport], off: Client[FastMCPTransport], tmp_path: Path
    ) -> None:
        await _load_five_zone(on, tmp_path)  # one session: both clients read the same model
        await _break_a_node_connection(on)
        with_feature = await call_tool(on, "check_model_integrity", model=ModelIntegrityResult)
        without = await call_tool(off, "check_model_integrity", model=ModelIntegrityResult)

        assert isinstance(with_feature, ModelIntegrityResult)
        assert isinstance(without, ModelIntegrityResult)
        assert without.checks_run == with_feature.checks_run[:-1]
        assert without.issues == [issue for issue in with_feature.issues if issue.category != "hvac_topology"]


def _without_feature_fields(summary: dict[str, Any]) -> dict[str, Any]:
    old = {k: v for k, v in summary.items() if k != "link_coverage"}
    for key, added in (("classified_warnings", ("kind", "affected_objects")), ("qa_flags", ("affected_objects",))):
        if old.get(key):
            old[key] = [{k: v for k, v in item.items() if k not in added} for item in old[key]]
    return old


class TestResultsSummary:
    async def test_off_has_no_linked_fields(self, off: Client[FastMCPTransport], tmp_path: Path) -> None:
        install_run("5ZoneAirCooled", tmp_path)
        summary = await read_resource_json(off, RESULTS)

        assert "link_coverage" not in summary
        assert summary["classified_warnings"]
        assert summary["qa_flags"]
        for warning in summary["classified_warnings"]:
            assert set(warning) == {"category", "message", "details"}
        for flag in summary["qa_flags"]:
            assert set(flag) == {"severity", "flag", "message"}
        assert "affected_objects" not in json.dumps(summary)

    async def test_off_links_nothing(
        self, off: Client[FastMCPTransport], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        state = install_run("5ZoneAirCooled", tmp_path)

        def refuse() -> None:
            raise AssertionError("results were linked with the feature off")

        monkeypatch.setattr(state, "try_results", refuse)
        assert await read_resource_json(off, RESULTS)

    async def test_on_has_them(self, on: Client[FastMCPTransport], tmp_path: Path) -> None:
        install_run("5ZoneAirCooled", tmp_path)
        summary = await read_resource_json(on, RESULTS)

        assert summary["link_coverage"]["resolved"] > 0
        (warning,) = summary["classified_warnings"]
        assert warning["kind"] == "sizing.system_flow_ratio"
        assert warning["affected_objects"] == [{"object_type": "AirLoopHVAC", "name": "VAV Sys 1"}]
        assert any(flag["affected_objects"] for flag in summary["qa_flags"])

    @pytest.mark.parametrize("run", ["5ZoneAirCooled", "MultiStory"])
    async def test_every_other_field_is_the_same(
        self, on: Client[FastMCPTransport], off: Client[FastMCPTransport], tmp_path: Path, run: str
    ) -> None:
        install_run(run, tmp_path)
        with_feature = await read_resource_json(on, RESULTS)
        without = await read_resource_json(off, RESULTS)

        assert without == _without_feature_fields(with_feature)
        assert without != with_feature


class TestPeakLoads:
    async def test_off_has_no_object_keys(self, off: Client[FastMCPTransport], tmp_path: Path) -> None:
        install_run("MultiStory", tmp_path)
        for analysis in (
            await call_tool(off, "analyze_peak_loads"),
            await read_resource_json(off, "idfkit://simulation/peak-loads"),
        ):
            assert isinstance(analysis, dict)
            assert "flag_details" not in analysis
            assert analysis["flags"]
            assert analysis["cooling"]["zones"]
            assert all("object" not in row for row in analysis["cooling"]["zones"] + analysis["heating"]["zones"])
            assert "affected_objects" not in json.dumps(analysis)

    async def test_off_text_and_structured_content_agree(self, off: Client[FastMCPTransport], tmp_path: Path) -> None:
        install_run("MultiStory", tmp_path)
        result = await off.call_tool("analyze_peak_loads", {})
        texts = [part.text for part in result.content if hasattr(part, "text")]

        assert result.structured_content is not None
        assert "flag_details" not in result.structured_content
        assert all("flag_details" not in text and "affected_objects" not in text for text in texts)

    async def test_on_has_them_and_every_other_field_is_the_same(
        self, on: Client[FastMCPTransport], off: Client[FastMCPTransport], tmp_path: Path
    ) -> None:
        install_run("MultiStory", tmp_path)
        with_feature = await call_tool(on, "analyze_peak_loads")
        without = await call_tool(off, "analyze_peak_loads")

        assert isinstance(with_feature, dict)
        assert isinstance(without, dict)
        assert [detail["flag"] for detail in with_feature["flag_details"]] == with_feature["flags"]
        assert all(row["object"]["object_type"] == "Zone" for row in with_feature["cooling"]["zones"])
        expected = {k: v for k, v in with_feature.items() if k != "flag_details"}
        for side in ("cooling", "heating"):
            zones = [{k: v for k, v in row.items() if k != "object"} for row in with_feature[side]["zones"]]
            expected[side] = {**with_feature[side], "zones": zones}
        assert without == expected


class TestUnrelatedToolsAreUntouched:
    async def test_a_model_reads_the_same_in_both_modes(
        self, on: Client[FastMCPTransport], off: Client[FastMCPTransport], tmp_path: Path
    ) -> None:
        await _load_five_zone(on, tmp_path)
        for name, arguments in (
            ("validate_model", {}),
            ("list_objects", {"object_type": "Zone"}),
            ("get_zone_properties", {}),
            ("search_objects", {"query": "Cooling Coil"}),
        ):
            assert await call_tool(off, name, arguments) == await call_tool(on, name, arguments), name
        for uri in ("idfkit://model/summary", "idfkit://model/references/SPACE1-1"):
            assert await read_resource_json(off, uri) == await read_resource_json(on, uri), uri
