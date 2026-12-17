"""Tests for simulation tools."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastmcp.exceptions import ToolError
from idfkit.simulation.parsers.sql import TabularRow as SQLTabularRow
from idfkit.simulation.result import SimulationResult
from idfkit.versions import ENERGYPLUS_VERSIONS

from idfkit_mcp.models import ListOutputVariablesResult
from idfkit_mcp.state import ServerState
from tests.conftest import call_tool


class TestResolveSimulationOutputDir:
    """IDFKIT_MCP_SIMULATION_DIR default and explicit-override behavior."""

    def test_explicit_wins(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from idfkit_mcp.tools.simulation import _resolve_simulation_output_dir

        monkeypatch.setenv("IDFKIT_MCP_SIMULATION_DIR", str(tmp_path))
        assert _resolve_simulation_output_dir("/explicit/path", "sess-x") == "/explicit/path"

    def test_env_var_creates_per_run_subdir(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from idfkit_mcp.tools.simulation import _resolve_simulation_output_dir

        monkeypatch.setenv("IDFKIT_MCP_SIMULATION_DIR", str(tmp_path))
        resolved = _resolve_simulation_output_dir(None, "sess-y")
        assert resolved is not None
        run_dir = Path(resolved)
        assert run_dir.is_dir()
        assert run_dir.parent == tmp_path
        assert run_dir.name.startswith("sess-y-")

    def test_env_unset_returns_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from idfkit_mcp.tools.simulation import _resolve_simulation_output_dir

        monkeypatch.delenv("IDFKIT_MCP_SIMULATION_DIR", raising=False)
        assert _resolve_simulation_output_dir(None, "sess-z") is None


class TestRunSimulation:
    async def test_no_model(self, client: object) -> None:
        with pytest.raises(ToolError):
            await call_tool(client, "run_simulation")

    async def test_no_weather(self, client: object, state_with_model: ServerState) -> None:
        with pytest.raises(ToolError):
            await call_tool(client, "run_simulation")

    async def test_annual_without_weather_is_refused(self, client: object, state_with_model: ServerState) -> None:
        state_with_model.weather_file = None
        with pytest.raises(ToolError, match="weather_file"):
            await call_tool(client, "run_simulation", {"annual": True})

    async def test_design_day_with_annual_is_refused(self, client: object, state_with_model: ServerState) -> None:
        with pytest.raises(ToolError, match="cannot both be True"):
            await call_tool(client, "run_simulation", {"design_day": True, "annual": True})

    async def test_output_directory_accepted(self, client: object, state_with_model: ServerState) -> None:
        with pytest.raises(ToolError, match=r"weather|No weather"):
            await call_tool(client, "run_simulation", {"output_directory": "/tmp/test_out"})  # noqa: S108

    async def test_defaults_to_latest_energyplus(self, client: object, state_with_model: ServerState) -> None:
        with patch("idfkit.simulation.config.find_energyplus") as mock_find:
            mock_find.side_effect = RuntimeError("test stop")
            with pytest.raises(ToolError):
                await call_tool(client, "run_simulation", {"design_day": True})
            mock_find.assert_called_once_with(path=None, version=None)

    async def test_adds_output_sqlite_when_missing(
        self, client: object, state_with_model: ServerState, tmp_path: Path
    ) -> None:
        fake_config = SimpleNamespace(
            version=(25, 2, 0),
            install_dir=Path("/fake/energyplus"),
            executable=Path("/fake/energyplus/energyplus"),
        )
        fake_errors = SimpleNamespace(
            fatal_count=0,
            severe_count=0,
            warning_count=0,
            has_fatal=False,
            has_severe=False,
            simulation_complete=True,
        )
        fake_result = SimpleNamespace(
            success=True,
            runtime_seconds=0.1,
            run_dir=tmp_path / "fake-run",
            errors=fake_errors,
        )

        async def _fake_simulate(doc: object, **_kwargs: object) -> object:
            collection = doc.get_collection("Output:SQLite")  # type: ignore[union-attr]
            sqlite_object = collection.first()
            assert sqlite_object is not None
            assert sqlite_object.option_type == "SimpleAndTabular"
            return fake_result

        with (
            patch("idfkit.simulation.config.find_energyplus", return_value=fake_config),
            patch("idfkit.simulation.async_simulate", side_effect=_fake_simulate),
        ):
            result = await call_tool(client, "run_simulation", {"design_day": True})

        assert result["success"] is True
        # The original model must NOT be mutated — simulation runs on a copy.
        assert "Output:SQLite" not in state_with_model.document  # type: ignore[operator]

    async def test_design_day_without_weather_passes_none(
        self, client: object, state_with_model: ServerState, tmp_path: Path
    ) -> None:
        """idfkit 1.1.0 runs a design-day-only simulation for weather=None and refuses ``""``."""
        fake_config = SimpleNamespace(
            version=(25, 2, 0),
            install_dir=Path("/fake/energyplus"),
            executable=Path("/fake/energyplus/energyplus"),
        )
        fake_errors = SimpleNamespace(
            fatal_count=0,
            severe_count=0,
            warning_count=0,
            has_fatal=False,
            has_severe=False,
            simulation_complete=True,
        )
        fake_result = SimpleNamespace(
            success=True,
            runtime_seconds=0.1,
            run_dir=tmp_path / "fake-run",
            errors=fake_errors,
        )
        state_with_model.weather_file = None

        with (
            patch("idfkit.simulation.config.find_energyplus", return_value=fake_config),
            patch("idfkit.simulation.async_simulate", return_value=fake_result) as mock_simulate,
        ):
            await call_tool(client, "run_simulation", {"design_day": True})

        assert mock_simulate.call_args.kwargs["weather"] is None

    async def test_upgrades_existing_output_sqlite(
        self, client: object, state_with_model: ServerState, tmp_path: Path
    ) -> None:
        doc = state_with_model.document
        doc.add("Output:SQLite", "", option_type="Simple")  # type: ignore[union-attr]

        fake_config = SimpleNamespace(
            version=(25, 2, 0),
            install_dir=Path("/fake/energyplus"),
            executable=Path("/fake/energyplus/energyplus"),
        )
        fake_errors = SimpleNamespace(
            fatal_count=0,
            severe_count=0,
            warning_count=0,
            has_fatal=False,
            has_severe=False,
            simulation_complete=True,
        )
        fake_result = SimpleNamespace(
            success=True,
            runtime_seconds=0.1,
            run_dir=tmp_path / "fake-run",
            errors=fake_errors,
        )

        async def _fake_simulate(doc: object, **_kwargs: object) -> object:
            collection = doc.get_collection("Output:SQLite")  # type: ignore[union-attr]
            sqlite_object = collection.first()
            assert sqlite_object is not None
            assert sqlite_object.option_type == "SimpleAndTabular"
            return fake_result

        with (
            patch("idfkit.simulation.config.find_energyplus", return_value=fake_config),
            patch("idfkit.simulation.async_simulate", side_effect=_fake_simulate),
        ):
            result = await call_tool(client, "run_simulation", {"design_day": True})

        assert result["success"] is True
        # The original model must NOT be mutated — simulation runs on a copy.
        collection = state_with_model.document.get_collection("Output:SQLite")  # type: ignore[union-attr]
        sqlite_object = collection.first()
        assert sqlite_object is not None
        assert sqlite_object.option_type == "Simple"  # unchanged

    async def test_emits_meta_billing_on_response(
        self, client: object, state_with_model: ServerState, tmp_path: Path
    ) -> None:
        """run_simulation attaches _meta.billing with runtime/cpu/artifact stats."""
        fake_config = SimpleNamespace(
            version=(25, 2, 0),
            install_dir=Path("/fake/energyplus"),
            executable=Path("/fake/energyplus/energyplus"),
        )
        fake_errors = SimpleNamespace(
            fatal_count=0,
            severe_count=0,
            warning_count=0,
            has_fatal=False,
            has_severe=False,
            simulation_complete=True,
        )
        run_dir = tmp_path / "fake-run"
        run_dir.mkdir()
        # Synthesise two artifacts so the emitter has something to report.
        (run_dir / "eplusout.sql").write_bytes(b"x" * 500)
        (run_dir / "eplusout.err").write_text("done")

        fake_result = SimpleNamespace(
            success=True,
            runtime_seconds=0.1,
            run_dir=run_dir,
            errors=fake_errors,
        )

        async def _fake_simulate(_doc: object, **_kwargs: object) -> object:
            return fake_result

        with (
            patch("idfkit.simulation.config.find_energyplus", return_value=fake_config),
            patch("idfkit.simulation.async_simulate", side_effect=_fake_simulate),
        ):
            # Use client.call_tool directly so we get the full CallToolResult
            # including meta — the conftest helper discards it.
            raw = await client.call_tool("run_simulation", {"design_day": True})  # type: ignore[attr-defined]

        assert raw.structured_content["success"] is True
        billing = (raw.meta or {}).get("billing")
        assert billing is not None, "run_simulation must emit _meta.billing"
        assert billing["schema_version"] == "1"
        assert billing["tool"] == "run_simulation"
        assert billing["runtime_ms"] >= 0
        assert billing["cpu_seconds"] >= 0.0
        artifact_names = {a["name"] for a in billing["artifacts"]}
        assert artifact_names == {"eplusout.sql", "eplusout.err"}
        eplusout_sql = next(a for a in billing["artifacts"] if a["name"] == "eplusout.sql")
        assert eplusout_sql["bytes"] == 500


class TestListOutputVariables:
    async def test_no_simulation(self, client: object) -> None:
        with pytest.raises(ToolError):
            await call_tool(client, "list_output_variables")

    async def test_falls_back_to_sql_when_rdd_and_mdd_are_empty(
        self, client: object, state_with_sql_only_simulation: ServerState
    ) -> None:
        result = await call_tool(client, "list_output_variables", model=ListOutputVariablesResult)
        assert result.total_available == 3
        assert result.returned == 3
        assert {item.name for item in result.variables} == {
            "Zone Mean Air Temperature",
            "Site Outdoor Air Drybulb Temperature",
            "Electricity:Facility",
        }

    async def test_sql_fallback_respects_search(
        self, client: object, state_with_sql_only_simulation: ServerState
    ) -> None:
        result = await call_tool(client, "list_output_variables", {"search": "Drybulb"}, ListOutputVariablesResult)
        assert result.total_available == 3
        assert result.returned == 1
        assert result.variables[0].name == "Site Outdoor Air Drybulb Temperature"

    async def test_search_invalid_regex_raises(
        self, client: object, state_with_sql_only_simulation: ServerState
    ) -> None:
        """An invalid regex pattern is rejected with a clear error."""
        with pytest.raises(ToolError, match="Invalid regex"):
            await call_tool(client, "list_output_variables", {"search": "[invalid"})

    async def test_search_regex_works(self, client: object, state_with_sql_only_simulation: ServerState) -> None:
        """Valid regex patterns still work as expected."""
        result = await call_tool(
            client, "list_output_variables", {"search": "^Zone.*Temperature$"}, ListOutputVariablesResult
        )
        assert result.returned == 1
        assert result.variables[0].name == "Zone Mean Air Temperature"

    async def test_sql_fallback_ignores_thread_bound_cached_sql(
        self, client: object, state_with_sql_only_simulation: ServerState, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _raise_thread_error(_self: SimulationResult) -> object:
            msg = "SQLite objects created in a thread can only be used in that same thread"
            raise RuntimeError(msg)

        monkeypatch.setattr(SimulationResult, "sql", property(_raise_thread_error))

        result = await call_tool(client, "list_output_variables", model=ListOutputVariablesResult)
        assert result.total_available == 3
        assert result.returned == 3


class TestQueryTimeseries:
    async def test_no_simulation(self, client: object) -> None:
        with pytest.raises(ToolError):
            await call_tool(client, "query_timeseries", {"variable_name": "Zone Mean Air Temperature"})

    async def test_meter_with_null_key_value(
        self, client: object, state_with_sql_only_simulation: ServerState, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake_ts = SimpleNamespace(
            variable_name="DistrictCooling:Facility",
            key_value=None,
            units="J",
            frequency="Hourly",
            timestamps=[datetime(2013, 1, 1, 1, 0, 0)],
            values=[123.0],
        )
        monkeypatch.setattr("idfkit.simulation.parsers.sql.SQLResult.get_timeseries", lambda *_args, **_kwargs: fake_ts)

        result = await call_tool(
            client,
            "query_timeseries",
            {
                "variable_name": "DistrictCooling:Facility",
                "key_value": "*",
                "frequency": "Hourly",
                "environment": "annual",
            },
        )

        assert result["variable_name"] == "DistrictCooling:Facility"
        assert result["key_value"] is None
        assert result["returned"] == 1

    async def test_environment_all_labels_each_point(
        self,
        client: object,
        state_with_sql_only_simulation: ServerState,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """``environment="all"`` reads each environment separately and labels its points."""
        calls = _patch_environment_series(monkeypatch)

        result = await call_tool(
            client,
            "query_timeseries",
            {"variable_name": "Site Outdoor Air Drybulb Temperature", "environment": "all", "limit": 2},
        )

        assert calls == ["sizing", "annual"]
        # The design day and the run period share a timestamp; only the label tells them apart.
        assert result["data"] == [
            {"timestamp": "2013-07-21T01:00:00", "value": 30.0, "environment": "sizing"},
            {"timestamp": "2013-07-21T02:00:00", "value": 29.0, "environment": "sizing"},
            {"timestamp": "2013-07-21T01:00:00", "value": 21.0, "environment": "annual"},
            {"timestamp": "2013-07-21T02:00:00", "value": 20.0, "environment": "annual"},
        ]
        assert result["total_points"] == 6
        assert result["returned"] == 4

    async def test_environment_all_skips_an_environment_without_data(
        self,
        client: object,
        state_with_sql_only_simulation: ServerState,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _patch_environment_series(monkeypatch, missing={"sizing"})

        result = await call_tool(
            client,
            "query_timeseries",
            {"variable_name": "Site Outdoor Air Drybulb Temperature", "environment": "all"},
        )

        assert {row["environment"] for row in result["data"]} == {"annual"}
        assert result["total_points"] == 3

    async def test_environment_all_without_any_data_raises(
        self,
        client: object,
        state_with_sql_only_simulation: ServerState,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        calls = _patch_environment_series(monkeypatch, missing={"sizing", "annual", "all"})

        with pytest.raises(ToolError, match="no data for all"):
            await call_tool(
                client,
                "query_timeseries",
                {"variable_name": "Site Outdoor Air Drybulb Temperature", "environment": "all"},
            )
        assert calls == ["sizing", "annual", "all"]

    async def test_other_environments_stay_unlabelled(
        self,
        client: object,
        state_with_sql_only_simulation: ServerState,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        calls = _patch_environment_series(monkeypatch)

        result = await call_tool(
            client,
            "query_timeseries",
            {"variable_name": "Site Outdoor Air Drybulb Temperature", "environment": "annual"},
        )

        assert calls == ["annual"]
        assert all("environment" not in row or row["environment"] is None for row in result["data"])


class TestTryFloat:
    """Tabular cells are parsed through idfkit's ``TabularRow.as_float``."""

    @staticmethod
    def _row(value: str) -> SQLTabularRow:
        return SQLTabularRow("R", "Entire Facility", "End Uses", "Heating", "Electricity", "GJ", value)

    def test_numeric_cell(self) -> None:
        from idfkit_mcp.tools.simulation import _try_float  # pyright: ignore[reportPrivateUsage]

        assert _try_float(self._row("12.50")) == 12.5

    @pytest.mark.parametrize("value", ["", "ZONE ONE", "01-JAN-00:00"])
    def test_non_numeric_cell_is_none(self, value: str) -> None:
        from idfkit_mcp.tools.simulation import _try_float  # pyright: ignore[reportPrivateUsage]

        assert _try_float(self._row(value)) is None


class TestBuildSimulationReport:
    """The report viewer reads the building name from the loaded model."""

    def test_building_name_from_model(
        self,
        state_with_model: ServerState,
        state_with_sql_only_simulation: ServerState,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from idfkit_mcp.tools import simulation

        monkeypatch.setattr(simulation, "_collect_tabular_sections", lambda _sql: ([], 0))
        building = state_with_model.require_model().building.first()
        assert building is not None
        building.name = "Head Office"

        assert simulation.build_simulation_report().building_name == "Head Office"

    def test_building_name_without_model(
        self, state_with_sql_only_simulation: ServerState, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from idfkit_mcp.tools import simulation

        monkeypatch.setattr(simulation, "_collect_tabular_sections", lambda _sql: ([], 0))

        assert simulation.build_simulation_report().building_name == "Unknown"


class TestExportTimeseries:
    async def test_no_simulation(self, client: object) -> None:
        with pytest.raises(ToolError):
            await call_tool(client, "export_timeseries", {"variable_name": "Zone Mean Air Temperature"})

    async def test_meter_with_null_key_value(
        self,
        client: object,
        state_with_sql_only_simulation: ServerState,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        fake_ts = SimpleNamespace(
            variable_name="DistrictCooling:Facility",
            key_value=None,
            units="J",
            frequency="Hourly",
            timestamps=[datetime(2013, 1, 1, 1, 0, 0)],
            values=[456.0],
        )
        monkeypatch.setattr("idfkit.simulation.parsers.sql.SQLResult.get_timeseries", lambda *_args, **_kwargs: fake_ts)

        monkeypatch.chdir(tmp_path)
        result = await call_tool(
            client,
            "export_timeseries",
            {
                "variable_name": "DistrictCooling:Facility",
                "key_value": "*",
                "frequency": "Hourly",
                "environment": "annual",
                "output_path": "district_cooling.csv",
            },
        )

        assert result["variable_name"] == "DistrictCooling:Facility"
        assert result["key_value"] is None
        assert result["rows"] == 1
        assert (tmp_path / "district_cooling.csv").exists()

    async def test_environment_all_writes_an_environment_column(
        self,
        client: object,
        state_with_sql_only_simulation: ServerState,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        _patch_environment_series(monkeypatch)
        monkeypatch.chdir(tmp_path)

        result = await call_tool(
            client,
            "export_timeseries",
            {
                "variable_name": "Site Outdoor Air Drybulb Temperature",
                "environment": "all",
                "output_path": "drybulb.csv",
            },
        )

        lines = (tmp_path / "drybulb.csv").read_text().splitlines()
        assert lines[0] == "environment,timestamp,Site Outdoor Air Drybulb Temperature [C]"
        assert lines[1] == "sizing,2013-07-21T01:00:00,30.0"
        assert lines[4] == "annual,2013-07-21T01:00:00,21.0"
        assert result["rows"] == 6

    async def test_default_path_differs_per_key(
        self,
        client: object,
        state_with_sql_only_simulation: ServerState,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Exporting one variable for two zones writes two files, not one overwritten file."""

        def fake_get_timeseries(*_args: object, **kwargs: object) -> SimpleNamespace:
            return SimpleNamespace(
                variable_name="Zone Mean Air Temperature",
                key_value=kwargs["key_value"],
                units="C",
                frequency="Hourly",
                timestamps=[datetime(2013, 1, 1, 1, 0, 0)],
                values=[21.0],
            )

        monkeypatch.setattr("idfkit.simulation.parsers.sql.SQLResult.get_timeseries", fake_get_timeseries)

        first = await call_tool(
            client, "export_timeseries", {"variable_name": "Zone Mean Air Temperature", "key_value": "OFFICE"}
        )
        second = await call_tool(
            client, "export_timeseries", {"variable_name": "Zone Mean Air Temperature", "key_value": "CORRIDOR"}
        )
        default = await call_tool(client, "export_timeseries", {"variable_name": "Zone Mean Air Temperature"})

        assert Path(first["path"]).name == "timeseries_zone_mean_air_temperature_office.csv"
        assert Path(second["path"]).name == "timeseries_zone_mean_air_temperature_corridor.csv"
        assert Path(default["path"]).name == "timeseries_zone_mean_air_temperature.csv"
        assert Path(first["path"]).exists()
        assert Path(second["path"]).exists()

    async def test_export_rejects_path_outside_cwd(
        self,
        client: object,
        state_with_sql_only_simulation: ServerState,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        monkeypatch.chdir(tmp_path)
        with pytest.raises(ToolError, match="allowed directory"):
            await call_tool(
                client,
                "export_timeseries",
                {"variable_name": "Test", "output_path": "/tmp/evil.csv"},  # noqa: S108
            )


class TestEnsureSqliteOutput:
    """Unit tests for _ensure_sqlite_output pre-flight function."""

    def test_adds_output_sqlite_when_missing(self, state_with_model: ServerState) -> None:
        from idfkit_mcp.tools.simulation import _ensure_sqlite_output

        doc = state_with_model.require_model()
        assert "Output:SQLite" not in doc
        _ensure_sqlite_output(doc)
        obj = doc["Output:SQLite"].first()
        assert obj is not None
        assert obj.option_type == "SimpleAndTabular"

    def test_upgrades_simple_to_simple_and_tabular(self, state_with_model: ServerState) -> None:
        from idfkit_mcp.tools.simulation import _ensure_sqlite_output

        doc = state_with_model.require_model()
        doc.add("Output:SQLite", "", option_type="Simple")
        _ensure_sqlite_output(doc)
        assert doc["Output:SQLite"].first().option_type == "SimpleAndTabular"

    def test_leaves_simple_and_tabular_unchanged(self, state_with_model: ServerState) -> None:
        from idfkit_mcp.tools.simulation import _ensure_sqlite_output

        doc = state_with_model.require_model()
        doc.add("Output:SQLite", "", option_type="SimpleAndTabular")
        _ensure_sqlite_output(doc)
        assert len(list(doc["Output:SQLite"])) == 1

    def test_overrides_output_control_files(self, state_with_model: ServerState) -> None:
        from idfkit_mcp.tools.simulation import _ensure_sqlite_output

        doc = state_with_model.require_model()
        doc.add("OutputControl:Files", output_sqlite="No", output_tabular="No")
        _ensure_sqlite_output(doc)
        ctrl = doc["OutputControl:Files"].first()
        assert ctrl.output_sqlite == "Yes"
        assert ctrl.output_tabular == "Yes"

    def test_overrides_output_control_files_on_9_4_model(self) -> None:
        from idfkit import new_document
        from idfkit.versioned import IDFDocumentV9_4

        from idfkit_mcp.tools.simulation import _ensure_sqlite_output

        doc = new_document(IDFDocumentV9_4)
        doc.add("OutputControl:Files", output_sqlite="No", output_tabular="No")
        _ensure_sqlite_output(doc)
        ctrl = doc["OutputControl:Files"].first()
        assert ctrl is not None
        assert ctrl.output_sqlite == "Yes"
        assert ctrl.output_tabular == "Yes"

    @pytest.mark.parametrize("version", ENERGYPLUS_VERSIONS, ids=lambda v: ".".join(map(str, v)))
    def test_ensure_sqlite_output_on_every_release(self, version: tuple[int, int, int]) -> None:
        """Every supported release passes, including any release idfkit adopts later."""
        from idfkit import new_document

        from idfkit_mcp.tools.simulation import _ensure_sqlite_output

        doc = new_document(version=version)
        if version >= (9, 4, 0):
            doc.add("OutputControl:Files", output_sqlite="No", output_tabular="No")
        _ensure_sqlite_output(doc)
        sqlite = doc["Output:SQLite"].first()
        assert sqlite is not None
        assert sqlite.option_type == "SimpleAndTabular"
        if version >= (9, 4, 0):
            ctrl = doc["OutputControl:Files"].first()
            assert ctrl is not None
            assert ctrl.output_sqlite == "Yes"

    def test_model_before_output_control_files_gets_sqlite(self) -> None:
        from idfkit import new_document
        from idfkit.versioned import IDFDocumentV9_3

        from idfkit_mcp.tools.simulation import _ensure_sqlite_output

        doc = new_document(IDFDocumentV9_3)
        _ensure_sqlite_output(doc)
        sqlite = doc["Output:SQLite"].first()
        assert sqlite is not None
        assert sqlite.option_type == "SimpleAndTabular"
        assert "OutputControl:Files" not in doc

    def test_leaves_output_control_files_yes_unchanged(self, state_with_model: ServerState) -> None:
        from idfkit_mcp.tools.simulation import _ensure_sqlite_output

        doc = state_with_model.require_model()
        doc.add("OutputControl:Files", output_sqlite="Yes", output_tabular="Yes")
        _ensure_sqlite_output(doc)
        ctrl = doc["OutputControl:Files"].first()
        assert ctrl.output_sqlite == "Yes"
        assert ctrl.output_tabular == "Yes"


class TestEnsureSummaryReports:
    """Unit tests for _ensure_summary_reports pre-flight function."""

    def test_adds_reports_when_missing(self, state_with_model: ServerState) -> None:
        from idfkit_mcp.tools.simulation import _REQUIRED_SUMMARY_REPORTS, _ensure_summary_reports

        doc = state_with_model.require_model()
        assert "Output:Table:SummaryReports" not in doc
        _ensure_summary_reports(doc)
        obj = doc["Output:Table:SummaryReports"].first()
        assert obj is not None
        names = {group.report_name for group in obj.reports}
        assert names == set(_REQUIRED_SUMMARY_REPORTS)

    def test_appends_missing_reports_to_existing(self, state_with_model: ServerState) -> None:
        from idfkit_mcp.tools.simulation import _ensure_summary_reports

        doc = state_with_model.require_model()
        doc.add(
            "Output:Table:SummaryReports",
            fields={"reports": [{"report_name": "AnnualBuildingUtilityPerformanceSummary"}]},
        )
        _ensure_summary_reports(doc)
        obj = doc["Output:Table:SummaryReports"].first()
        existing = {group.report_name for group in obj.reports}
        # Original report preserved
        assert "AnnualBuildingUtilityPerformanceSummary" in existing
        # New ones appended
        assert "SensibleHeatGainSummary" in existing
        assert "HVACSizingSummary" in existing

    def test_skips_when_all_summary_present(self, state_with_model: ServerState) -> None:
        from idfkit_mcp.tools.simulation import _ensure_summary_reports

        doc = state_with_model.require_model()
        doc.add("Output:Table:SummaryReports", fields={"reports": [{"report_name": "AllSummary"}]})
        _ensure_summary_reports(doc)
        obj = doc["Output:Table:SummaryReports"].first()
        # Should not append anything — AllSummary covers everything
        assert [group.report_name for group in obj.reports] == ["AllSummary"]

    def test_skips_when_already_present(self, state_with_model: ServerState) -> None:
        from idfkit_mcp.tools.simulation import _REQUIRED_SUMMARY_REPORTS, _ensure_summary_reports

        doc = state_with_model.require_model()
        doc.add(
            "Output:Table:SummaryReports",
            fields={"reports": [{"report_name": name} for name in sorted(_REQUIRED_SUMMARY_REPORTS)]},
        )
        _ensure_summary_reports(doc)
        obj = doc["Output:Table:SummaryReports"].first()
        # Nothing appended beyond what's already there
        assert len(obj.reports) == len(_REQUIRED_SUMMARY_REPORTS)


def _patch_environment_series(monkeypatch: pytest.MonkeyPatch, missing: set[str] | None = None) -> list[object]:
    """Patch ``get_timeseries`` to return one series per environment, recording each call's environment.

    The sizing and annual series share their first timestamps, as a summer design day and the run
    period do. An environment listed in ``missing`` raises ``ResultLookupError`` as idfkit does.
    """
    from idfkit.exceptions import ResultLookupError

    hours = [datetime(2013, 7, 21, h, 0, 0) for h in (1, 2, 3)]
    values = {"sizing": [30.0, 29.0, 28.0], "annual": [21.0, 20.0, 19.0]}
    calls: list[object] = []

    def fake_get_timeseries(*_args: object, **kwargs: object) -> SimpleNamespace:
        environment = kwargs.get("environment")
        calls.append(environment)
        if missing and environment in missing:
            raise ResultLookupError(f"no data for {environment}")
        return SimpleNamespace(
            variable_name="Site Outdoor Air Drybulb Temperature",
            key_value="Environment",
            units="C",
            frequency="Hourly",
            timestamps=hours,
            values=values.get(str(environment), values["annual"]),
        )

    monkeypatch.setattr("idfkit.simulation.parsers.sql.SQLResult.get_timeseries", fake_get_timeseries)
    return calls


class TestUnmetHours:
    """Unmet hours come from EnergyPlus's Facility row and are judged against 90.1's combined 300."""

    @staticmethod
    def _sql(rows: list[tuple[str, str, str]]) -> SimpleNamespace:
        cells = [
            SQLTabularRow("SystemSummary", "Entire Facility", "Time Setpoint Not Met", r, c, "hr", v)
            for r, c, v in rows
        ]
        return SimpleNamespace(get_tabular_data=lambda **_: cells)

    def test_facility_row_is_used_not_the_zone_sum(self) -> None:
        from idfkit_mcp.tools.simulation import _query_unmet_hours

        sql = self._sql([
            ("ZONE A", "During Heating", "200"),
            ("ZONE A", "During Occupied Heating", "150"),
            ("ZONE A", "During Occupied Cooling", "10"),
            ("ZONE B", "During Heating", "200"),
            ("ZONE B", "During Occupied Heating", "150"),
            ("ZONE B", "During Occupied Cooling", "20"),
            ("Facility", "During Heating", "210"),
            ("Facility", "During Occupied Heating", "160"),
            ("Facility", "During Cooling", "40"),
            ("Facility", "During Occupied Cooling", "25"),
        ])
        unmet = _query_unmet_hours(sql)
        assert (unmet.heating, unmet.cooling) == (160, 25)
        assert unmet.notes == ()
        assert [r.zone for r in unmet.rows] == ["ZONE A", "ZONE B"]
        assert unmet.rows[0].occupied_heating_hours == 150

    def test_without_facility_row_takes_the_largest_zone(self) -> None:
        from idfkit_mcp.tools.simulation import _query_unmet_hours

        sql = self._sql([
            ("ZONE A", "During Occupied Heating", "120"),
            ("ZONE B", "During Occupied Heating", "90"),
            ("ZONE B", "During Occupied Cooling", "30"),
        ])
        unmet = _query_unmet_hours(sql)
        assert (unmet.heating, unmet.cooling) == (120, 30)
        assert len(unmet.notes) == 2

    def test_zero_occupied_hours_are_not_missing(self) -> None:
        from idfkit_mcp.tools.simulation import _query_unmet_hours

        sql = self._sql([
            ("ZONE A", "During Heating", "500"),
            ("ZONE A", "During Occupied Heating", "0"),
            ("ZONE A", "During Occupied Cooling", "0"),
        ])
        assert _query_unmet_hours(sql).heating == 0

    def test_partial_facility_row_falls_back_per_kind(self) -> None:
        from idfkit_mcp.tools.simulation import _query_unmet_hours

        sql = self._sql([
            ("ZONE A", "During Occupied Heating", "80"),
            ("ZONE A", "During Occupied Cooling", "70"),
            ("Facility", "During Occupied Heating", "90"),
        ])
        unmet = _query_unmet_hours(sql)
        assert (unmet.heating, unmet.cooling) == (90, 70)
        assert len(unmet.notes) == 1
        assert "cooling" in unmet.notes[0]

    def test_empty_table_has_no_totals(self) -> None:
        from idfkit_mcp.tools.simulation import _build_qa_flags, _query_unmet_hours

        unmet = _query_unmet_hours(self._sql([]))
        assert (unmet.heating, unmet.cooling, unmet.notes) == (None, None, ())
        errors = SimpleNamespace(has_fatal=False, has_severe=False)
        assert not [f for f in _build_qa_flags(errors, None, None, [], sql_available=True) if "unmet" in f.flag]

    @pytest.mark.parametrize(
        ("heating", "cooling", "flag"),
        [
            (100, 100, None),
            (200, 200, "unmet_hours_may_exceed_limit"),
            (310, 0, "high_unmet_hours"),
            (1200, 50, "very_high_unmet_hours"),
        ],
    )
    def test_flags_follow_the_combined_limit(self, heating: float, cooling: float, flag: str | None) -> None:
        from idfkit_mcp.tools.simulation import _build_qa_flags

        errors = SimpleNamespace(has_fatal=False, has_severe=False)
        flags = {f.flag for f in _build_qa_flags(errors, heating, cooling, [], sql_available=True)}
        unmet_flags = {f for f in flags if "unmet" in f}
        assert unmet_flags == ({flag} if flag else set())

    def test_envelope_summary_is_requested(self) -> None:
        from idfkit_mcp.tools.simulation import _REQUIRED_SUMMARY_REPORTS

        assert "EnvelopeSummary" in _REQUIRED_SUMMARY_REPORTS

    def test_results_summary_reports_the_combined_range(self, tmp_path: Path) -> None:
        from contextlib import nullcontext

        from idfkit_mcp.tools import simulation

        cells = [
            SQLTabularRow("SystemSummary", "Entire Facility", "Time Setpoint Not Met", r, c, "hr", v)
            for r, c, v in [
                ("ZONE A", "During Occupied Heating", "180"),
                ("ZONE A", "During Occupied Cooling", "150"),
            ]
        ]

        def tabular(*, report_name: str, table_name: str) -> list[SQLTabularRow]:
            return cells if table_name == "Time Setpoint Not Met" else []

        sql = SimpleNamespace(get_tabular_data=tabular)
        errors = SimpleNamespace(
            fatal=[],
            severe=[],
            warnings=[],
            has_fatal=False,
            has_severe=False,
            fatal_count=0,
            severe_count=0,
            warning_count=0,
            summary=lambda: "",
        )
        result = SimpleNamespace(
            errors=errors, sql_path=tmp_path / "eplusout.sql", success=True, runtime_seconds=1.0, run_dir=tmp_path
        )
        state = SimpleNamespace(require_simulation_result=lambda: result)

        with (
            patch.object(simulation, "get_state", return_value=state),
            patch("idfkit.simulation.parsers.sql.SQLResult", return_value=nullcontext(sql)),
        ):
            summary = simulation.get_results_summary()

        assert (summary.total_unmet_heating_hours, summary.total_unmet_cooling_hours) == (180, 150)
        assert (summary.unmet_hours_combined_min, summary.unmet_hours_combined_max) == (180, 330)
        assert summary.notes is not None
        assert len(summary.notes) == 2  # no Facility row: one note per kind
        assert summary.qa_flags is not None
        assert {f.flag for f in summary.qa_flags} == {"unmet_hours_may_exceed_limit"}
