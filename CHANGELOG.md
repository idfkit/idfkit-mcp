# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.12.1] - 2026-11-21

### Changed

- The server requires idfkit 1.3.0rc2, whose loaders type a model as `AnyIDFDocument`: what every
  supported EnergyPlus release declares. The server's document is annotated so, and
  `run_simulation` reaches `OutputControl:Files`, which arrived in 9.4, through
  `as_version(doc, since="9.4")`. ([#100](https://github.com/idfkit/idfkit-mcp/pull/100))
- `check_model_integrity`, `get_zone_properties`, `view_schedules` and `run_simulation` read
  fields through idfkit's typed objects, so pyright reports a misspelled field or one some
  supported release lacks, and create objects through typed collections. A model that leaves a
  required field blank is still checked: the object is skipped, as before, rather than ending
  the check that read it. Tool output is unchanged.
  ([#99](https://github.com/idfkit/idfkit-mcp/pull/99))
- The offer `notify-dependents.yml` sends after a release names that release: it passes
  `offered_by` (`idfkit-mcp 0.12.0`) to each dependent's `bump-idfkit.yml`, so the pull request
  says which release offered the level.
- `notify-dependents.yml` waits until PyPI lists the release among the package's releases, which
  is what each dependent's order check reads, as well as serving the release's own metadata.

### Fixed

- The file manager and the four viewers render on claude.ai. Each app declares a fixed
  `_meta.ui.domain` under `idfkit.com`, which ChatGPT requires, but claude.ai refuses to render an
  app whose domain is not the first 32 hex characters of the SHA-256 of the server's public URL
  followed by `.claudemcpcontent.com`. For a client that identifies itself as Claude, the server now
  serves that domain, derived from the new `IDFKIT_MCP_PUBLIC_URL` variable, or no domain when the
  variable is unset. Other clients see the `idfkit.com` domains as before.
  ([#101](https://github.com/idfkit/idfkit-mcp/pull/101))
- Under idfkit 1.3.0rc2, `analyze_peak_loads` again reports a sizing or peak table the run did
  not write (a heating table after a design-day-only run, for example) as unavailable, instead
  of failing with `Not found`. ([#100](https://github.com/idfkit/idfkit-mcp/pull/100))

## [0.12.0] - 2026-11-13

### Added

- The site and the README adopt the idfkit visual identity at `identity-2026.5`. The `material` derivation and the files for `mcp.idfkit.com` are vendored under `docs/identity/` as the build of idfkit-brand wrote them; `mkdocs.yml` reads the palette, the logo, the favicon and the stylesheets from there, the fonts are self-hosted, and every page carries the favicon set, the social image and a footer with the ownership line and the family links. `docs/stylesheets/extra.css` holds layout rules only. The level is declared at `[tool.idfkit.identity]` in `pyproject.toml`, and `.github/workflows/check-identity.yml` checks the vendored files and the README header against the tag. ([#92](https://github.com/idfkit/idfkit-mcp/pull/92), [#93](https://github.com/idfkit/idfkit-mcp/pull/93))

### Changed

- The server requires idfkit 1.2.0, up from 1.1.1. The tools now run against that release of the library; see the [idfkit 1.2.0 changelog](https://github.com/idfkit/idfkit/blob/main/CHANGELOG.md) for its changes. ([#90](https://github.com/idfkit/idfkit-mcp/pull/90))

### Fixed

- The README states the server as it runs. It counts 39 tools in eleven categories, 10 resources and 4 resource templates; lists the upload tools, the `sse` transport, `--version` and the environment variables the server reads; names the tools that do not return Pydantic models; limits session persistence to the stdio transport and to authenticated or OpenAI HTTP sessions; states that no prebuilt Docker image is published; and describes the current release procedure. ([#94](https://github.com/idfkit/idfkit-mcp/pull/94))

- `trace_hvac` traces one HVAC node, `NodeList`, zone or component: the node uses with the role
  EnergyPlus gives each field, producers and consumers, controls, the loops it sits on (kind, side,
  branch and 0-based position, so a water coil reports its air loop and its plant loop), the containing
  equipment and what it contains, flow edges up and downstream with a component-category filter and a
  fluid filter, the connection findings touching it, and what the view could not cover. Errors list the
  closest names and never pick one. Its output schema lists the top-level fields only, which keeps it to about 580 tokens of
  `tools/list`; the full shape is in `docs/tools/hvac-topology.md`. Requires idfkit's `idfkit.hvac`.
- `get_hvac_topology` summarises every air, plant and condenser loop, or one: kind, fluid, supply and
  demand sides, zones served, setpoint nodes and connection findings per code. In `detail="chain"` each
  side is one flow-order string with parallel paths in braces; single-component parallel branches of one
  type collapse to a count (`7× Coil:Heating:Water`), and longer paths collapse only when they start at
  the same component, so a dual-duct system's two decks stay separate. A response stays within 8 KB by
  returning fewer whole loops and counting the rest in `omitted`. An unknown loop name is an error
  listing the closest loop names.
- `rename_node` renames a node in every field and `NodeList` entry that uses it, which `rename_object`
  cannot do because node names are not references. It returns the fields rewritten and the objects
  changed, refuses a new name that is already a node rather than merging two nodes, and is recorded in
  the change log.
- The `idfkit://model/hvac/{loop}` resource returns one loop in flow order, the same content as
  `get_hvac_topology(loop=..., detail="chain")`.
- `get_object_neighbourhood` walks the model graph around one object or node, 1 to 3 hops, across
  layers: objects joined by `reference` edges, and fluid nodes joined to objects by `flow` (object to node
  for an outlet, node to object for an inlet), `control` and loop `membership` edges. Object nodes carry
  their component category, fluid nodes their fluid. The walk can be limited to node kinds, edge kinds
  or component categories. It returns up to 20 nodes by default, and a response
  stays within 8 KB by keeping the longest breadth-first part of the walk that fits, never a partial node
  or edge; a cut walk sets `truncated`, counts `omitted_nodes` and lists the
  `frontier` to continue from. After a `run_simulation` in this session the walk also reaches the
  run's results: `result_fact` and `message` nodes joined to their objects by `result_link` edges with
  the link's `confidence` and `rule`, and `results_state` says `fresh` or `stale`; before a run, or for a
  run with no SQLite output, `unavailable` says why. Errors
  list the closest object or node names, or the valid kinds and categories, and never pick one. There is
  no export tool; from Python, `idfkit.graph.write_node_link` writes the graph as node-link JSON. Its
  output schema lists the top-level fields only; the full shape is in `docs/tools/graph.md`. Requires
  idfkit's `idfkit.graph`. `trace_hvac` names it as its nearest neighbour, and its error for an object
  with no node fields points to it.
- `get_object_results` returns what the last `run_simulation` in this session reported about one
  object or node: sizing rows and tabular cells as facts (zone facts carry the zone multiplier, since
  EnergyPlus reports them per instance), warnings and errors deduplicated by kind with occurrence
  counts, the output variables recorded for it, and its neighbours one hop away. Each list is bounded
  by `limit` with `total` and `omitted`, a response stays within 8 KB, `coverage` counts the run's
  result items no rule linked, and `results_state` reads `stale` once the model changed after the run.
  The resource `idfkit://simulation/objects/{object_type}/{name}` returns the same content. Results are
  linked by idfkit's `ResultIndex`; `docs/tools/results.md` gives the full shape. With it the tool
  listing goes from 17,322 tokens for 43 tools to 16,557 for 44, because `analyze_peak_loads` now
  lists a compact output schema.
- `run_simulation` records the document revision it simulated, the SHA-256 of the IDF text written
  for EnergyPlus (`simulation_model_hash`) and the run directory, so later answers can say whether
  results are fresh. `load_model`, `new_model` and `convert_osm_to_idf` forget the run.
- `idfkit://simulation/results` adds `affected_objects` to each QA flag, `kind` and
  `affected_objects` to each classified warning, and `link_coverage` to the summary.
  `analyze_peak_loads` adds the zone `object`, in the model's spelling, and `flag_details`
  (`{flag, affected_objects}`) beside the existing `flags`. No existing field changed.

### Changed

- `check_model_integrity` runs a seventh check group, `hvac_topology`: idfkit's static connection
  checks, reported as issues with `category="hvac_topology"` and the code at the start of the message
  (`[T010] …`). A branch naming a node its component does not have, and consecutive branch components
  that do not connect, are errors; an inlet nothing supplies is a warning. Beyond 50, findings are
  grouped by code with a count. No existing field changed.
- `add_object` and `batch_add_objects` refuse a name on an object type without a Name field, such
  as `Output:Meter`, `Output:SQLite` or `Timestep`. The error names the field to pass instead
  (`key_name="Electricity:Facility"`). A name there used to be accepted and then dropped on write,
  so an agent could add an `Output:Meter` without its meter or an `Output:SQLite` that wrote no
  file. `describe_object_type` now lists the first field of such types (`key_name` for
  `Output:Meter`), and the `name` parameter's description tells agents to leave it empty when
  `has_name` is false. Both come from idfkit (idfkit/idfkit#268).

### Fixed

- `check_model_integrity` reported a `ZoneHVAC:EquipmentConnections` that names a missing zone
  with an empty `object_name` and the message `ZoneHVAC:EquipmentConnections '' references…`,
  because the type has no Name field. The issue now names the zone the connections serve.

## [0.11.1] - 2026-10-19

### Fixed

- The server starts on Python 3.11. idfkit 1.1.0, which 0.11.0 requires, raised `ValueError` on import under Python 3.11, so `idfkit-mcp` 0.11.0 could not start on that version. This release requires idfkit 1.1.1, which corrects the import ([idfkit#232](https://github.com/idfkit/idfkit/pull/232)). Python 3.10, 3.12 and 3.13 were not affected. ([#88](https://github.com/idfkit/idfkit-mcp/pull/88))

## [0.11.0] - 2026-10-16

### Fixed

- `run_simulation` runs a design-day-only simulation (`design_day=True`, `annual=False`) without a weather file, as documented. It passed an empty string as the weather file, which idfkit 1.0.0 could not run; it now passes `None`, which idfkit 1.1.0 accepts for such a run. A request with `annual=True` and no weather file is refused by the tool with a message naming `weather_file`. ([#86](https://github.com/idfkit/idfkit-mcp/pull/86))
- `save_model` writes epJSON that EnergyPlus accepts. idfkit 1.0.0 wrote choice values and sizing keywords in spellings EnergyPlus's epJSON reader refuses, integer fields in repeating groups as `1.0`, and blank group fields as `""`; idfkit 1.1.0 corrects all four ([idfkit#226](https://github.com/idfkit/idfkit/pull/226)). ([#86](https://github.com/idfkit/idfkit-mcp/pull/86))
- `view_geometry` now draws surfaces where EnergyPlus places them. It resolves vertices with `idfkit.get_scene`, which applies zone origins, zone rotations and the building north axis under `GlobalGeometryRules`. Previously, models in relative coordinates were drawn up to 40 m from their simulated position ([#78](https://github.com/idfkit/idfkit-mcp/issues/78), [#83](https://github.com/idfkit/idfkit-mcp/pull/83)). Each surface's `azimuth` is consequently measured from true north rather than from building north, and the payload's `northAxis` is informational: it is already applied to the vertices and azimuths and must not be applied again.
- `view_geometry` reports surfaces it cannot place, with the reason, and geometry types it does not read, with their counts, in both the viewer payload (`unresolved`, `unattempted`) and the text summary. Previously such surfaces were omitted without notice. ([#83](https://github.com/idfkit/idfkit-mcp/pull/83))
- `analyze_peak_loads` no longer reports a 0 W peak after a design-day-only simulation, and no longer flags such a model as having no cooling or heating loads. EnergyPlus fills `SensibleHeatGainSummary` only from weather-file run periods. When it holds no peak, `cooling` and `heating` now report `available: false`, `peak_w: null` and an `unavailable_reason`, and `flags` states the same. The design-day loads remain in `sizing_cooling` and `sizing_heating`. ([#86](https://github.com/idfkit/idfkit-mcp/pull/86))
- The server reports its own version in the MCP `initialize` response. Previously it reported the FastMCP version (`3.2.0`). ([#86](https://github.com/idfkit/idfkit-mcp/pull/86))
- `list_objects` returns an empty list for a valid object type with no objects in the model. Previously it returned an error. A type the model's EnergyPlus version does not define is still an error. ([#86](https://github.com/idfkit/idfkit-mcp/pull/86))
- Errors raised by `idfkit` now reach the client in the documented categories and with readable text. Previously, an unknown object type arrived wrapped in quotes and with an escaped newline, because FastMCP's wrapping bypassed the server's error mapping. ([#86](https://github.com/idfkit/idfkit-mcp/pull/86))
- A duplicate-name error names `update_object` as the remedy. `new_model` already creates `Building`, `GlobalGeometryRules` and `SimulationControl`, so adding them again is the usual cause. ([#86](https://github.com/idfkit/idfkit-mcp/pull/86))
- `get_change_log` entries carry a summary of each change, for example `add_object: Zone name=Office`. Previously every summary was `null`. ([#86](https://github.com/idfkit/idfkit-mcp/pull/86))
- Expected tool errors are logged as one line, without a traceback. Unanticipated exceptions keep their traceback. ([#86](https://github.com/idfkit/idfkit-mcp/pull/86))

### Changed

- Requires idfkit 1.1.0, up from 1.0.0 ([#85](https://github.com/idfkit/idfkit-mcp/pull/85), [#86](https://github.com/idfkit/idfkit-mcp/pull/86)). In models read through `load_model`, numeric `Schedule:Compact` values are now numbers and blank fields inside repeating groups are absent; tool results reflect both. ([#86](https://github.com/idfkit/idfkit-mcp/pull/86))
- `docs/concepts/error-semantics.md` now describes the error shape the server emits, an MCP tool error with a text message, instead of a structured `{"error": ...}` object it never returned. ([#86](https://github.com/idfkit/idfkit-mcp/pull/86))

## [0.10.0] - 2026-10-14

### Added

- `idfkit-mcp --version` prints the server's version and the version of idfkit it runs, both read from the installed distributions.

### Changed

- **Breaking:** requires idfkit 1.0.0, up from 0.12.1 in 0.9.3. The pin is exact, so an environment that pins another idfkit version cannot install this release alongside it.
- `new_model` without a version now creates an EnergyPlus 26.2.0 model, which EnergyPlus 26.1.0 and earlier reject. Pass the version explicitly to target an older release. The documentation tools default to the 26.2 documentation for the same reason.

## [0.9.3] - 2026-05-11

### Added

- `remove_objects` tool for replace-all collection editing.

### Changed

- Simulation start log message now reports whether `readvars` is enabled.

## [0.9.2] - 2026-05-06

### Added

- `readvars` option on `run_simulation` to control post-processing of variable output.

## [0.9.1] - 2026-05-06

### Changed

- Bumped idfkit to 0.12.1 (via 0.11.0), pulling in upstream fixes and removing now-redundant type casts.

## [0.9.0] - 2026-04-27

### Added

- Object descriptions now include extensible-group field documentation and richer examples.

### Changed

- Bumped idfkit to 0.10.3; deprecation warnings from idfkit are now surfaced on tool responses so callers can react before behavior changes.
- Refactored extensible-field access to use the idfkit extensible API directly.

### Fixed

- Peak-load facility totals now account for zone multipliers, matching EnergyPlus aggregate rows.
- Session resolution uses stable identity instead of the rotating `Mcp-Session-Id`, so reconnects no longer lose state.

## [0.8.1] - 2026-04-22

### Fixed

- Auto-registered prefab renderer resources now have a `domain` set, preventing collisions between widget resources.

## [0.8.0] - 2026-04-22

### Added

- `include_all_fields` option on `list_objects` to return every field value rather than just headline columns.
- `run_simulation` responses now include `_meta.billing` for downstream cost accounting.
- Widget resources are tagged with a unique `AppConfig.domain` so multiple MCP Apps coexist cleanly.

## [0.7.0] - 2026-04-16

### Added

- `migrate_model` tool for forward-migrating IDF models via the IDFVersionUpdater transition binaries, plus a `migration/report` resource exposing per-step output and structural diffs.
- `load_model` accepts uploads from the MCP `FileUpload` provider.
- HTTP health-check endpoint for container orchestrators.

### Changed

- Bumped idfkit to 0.8.0.

### Fixed

- Embedded HTML widgets now enforce a minimum viewport height, preventing zero-sized iframes in some MCP clients.

## [0.6.0] - 2026-04-07

### Added

- `check_model_integrity` tool for domain-level QA (orphan objects, missing controls, boundary mismatches) beyond schema validation.
- `get_zone_properties` tool returning derived zone geometry and load metrics.
- `query_simulation_table` and `list_simulation_reports` tools for SQL-style access to EnergyPlus simulation results.
- `get_change_log` tool exposing the in-memory edit history of the loaded model.
- Simulation QA diagnostics in `get_results_summary` (unmet hours, end-use breakdowns, classified warnings, actionable flags).
- Peak load QA/QC analysis and simulation pre-flight checks.
- Interactive 3D geometry viewer (MCP Apps).
- Interactive schedule heatmap viewer (MCP Apps).
- Interactive simulation report viewer (MCP Apps).

### Changed

- Bumped idfkit minimum to 0.6.4.
- Polished server instructions and `validate_model` docstring to better steer agent workflows.

### Fixed

- Resource reads no longer drop session context over streamable HTTP transport.
- SQL queries open a fresh handle per call, fixing thread-affinity errors when the same session is hit concurrently.
- Resource templates no longer default to `text/plain`; the correct MIME type is now served.

### Security

- Hardened MCP tools against adversarial input shapes (oversized payloads, malformed types).

## [0.5.1] - 2026-03-27

### Changed

- Version bump only; no functional changes since 0.5.0.

## [0.5.0] - 2026-03-27

### Changed

- **Breaking:** Migrated read-only tools to MCP resources and slimmed the tool surface; callers that used the old `get_*`/`list_*` tools must switch to `idfkit://...` resource reads.
- Optimized docs search using a pre-computed index; large queries no longer block other concurrent session calls.

## [0.4.0] - 2026-03-26

### Added

- MCP resources for model summary, schema, objects, and simulation results.

### Changed

- **Breaking:** Migrated to FastMCP v3, which introduces middleware-based request handling and a new server lifecycle. Custom integrations that subclassed the old server may need updates.
- Tool parameters now use `Annotated[..., Field()]` for richer schemas, and default response limits were reduced to prevent oversized payloads.
- Response sizes are capped to prevent client OOM on large IDF models.

### Fixed

- `ctx: Context` parameters no longer leak into tool JSON schemas exposed to clients.
- MCP output discovery and object serialization for nested response models.

## [0.3.0] - 2026-03-26

### Added

- Comprehensive per-tool logging with configurable log levels for production debugging.

## [0.2.0] - 2026-03-26

### Added

- Per-session state isolation, so concurrent clients no longer share a single in-memory model.
- Singleton-object support via a `resolve_object` helper, simplifying access to objects like `Building` and `SimulationControl`.

## [0.1.1] - 2026-03-26

### Changed

- Bumped idfkit minimum to 0.6.1 to pick up an extensible-field bug fix.

## [0.1.0] - 2026-03-25

Initial public release.

### Added

- MCP server exposing idfkit to AI tools (Claude, Cursor, and 9 other client platforms documented in the README), with 25 tools spanning model authoring, simulation, weather lookup, and documentation search.
- Docker image and CLI entry point for running the server in different transports.
- Pydantic response models and structured output across all tools.
- Tool annotations, `Literal` parameter types, and OpenAI SDK compatibility.
- OpenStudio `.osm` → `.idf` conversion tool.
- Country filter and timeseries tools for weather and simulation results.
- Documentation tools with `doc_url` fields linking back to EnergyPlus docs.
- Session persistence across server restarts.
- PyPI trusted publishing (OIDC) for releases.

[unreleased]: https://github.com/idfkit/idfkit-mcp/compare/v0.12.1...HEAD
[0.12.1]: https://github.com/idfkit/idfkit-mcp/compare/v0.12.0...v0.12.1
[0.12.0]: https://github.com/idfkit/idfkit-mcp/compare/v0.11.1...v0.12.0
[0.11.1]: https://github.com/idfkit/idfkit-mcp/compare/v0.11.0...v0.11.1
[0.11.0]: https://github.com/idfkit/idfkit-mcp/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/idfkit/idfkit-mcp/compare/v0.9.3...v0.10.0
[0.9.3]: https://github.com/idfkit/idfkit-mcp/compare/v0.9.2...v0.9.3
[0.9.2]: https://github.com/idfkit/idfkit-mcp/compare/v0.9.1...v0.9.2
[0.9.1]: https://github.com/idfkit/idfkit-mcp/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/idfkit/idfkit-mcp/compare/v0.8.1...v0.9.0
[0.8.1]: https://github.com/idfkit/idfkit-mcp/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/idfkit/idfkit-mcp/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/idfkit/idfkit-mcp/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/idfkit/idfkit-mcp/compare/v0.5.1...v0.6.0
[0.5.1]: https://github.com/idfkit/idfkit-mcp/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/idfkit/idfkit-mcp/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/idfkit/idfkit-mcp/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/idfkit/idfkit-mcp/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/idfkit/idfkit-mcp/compare/0.1.1...v0.2.0
[0.1.1]: https://github.com/idfkit/idfkit-mcp/compare/v0.1.0...0.1.1
[0.1.0]: https://github.com/idfkit/idfkit-mcp/releases/tag/v0.1.0
