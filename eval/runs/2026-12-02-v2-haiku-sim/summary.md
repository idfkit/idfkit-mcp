# Evaluation run v2-haiku-sim

- started: 2026-12-02T21:24:28+00:00
- finished: 2026-12-03T01:19:51+00:00
- runner: `claude -p {prompt} --setting-sources  --tools  --system-prompt You are an assistant that edits EnergyPlus building energy models through the idfkit tools. Work only through those tools. --mcp-config {mcp_config} --strict-mcp-config --allowedTools mcp__idfkit --output-format stream-json --verbose`
- model: claude-haiku-5-5
- baseline kind: feature_off
- baseline revision: 33464d1, the treatment's checkout and lock file, with IDFKIT_MCP_MODEL_GRAPH=off
- baseline command: `uv run --project /home/user/idfkit-mcp-work idfkit-mcp`
- treatment revision: 33464d1
- treatment command: `uv run --project /home/user/idfkit-mcp-work idfkit-mcp`
- ablation: no
- withheld from both conditions: nothing
- repeats: 3
- schedule: (task, repeat) units shuffled and condition order drawn per unit with seed 14, 4 in flight
- cost: $37.35 over 228 sessions, retries included of a budget of $40.00
- bootstrap: seed 14, 10000 resamples, 95% percentile interval, task-level and clustered by fault type
- held-out invalid: none
- baseline server: 39 tools; idfkit-mcp 33464d1; idfkit 1.3.0 at 3eb236fc560a; reports `idfkit-mcp 0.12.1 (idfkit 1.3.0)`; environment `ENERGYPLUS_DIR=/usr/local/EnergyPlus-26-2-0 IDFKIT_MCP_MODEL_GRAPH=off`
- treatment server: 44 tools; idfkit-mcp 33464d1; idfkit 1.3.0 at 3eb236fc560a; reports `idfkit-mcp 0.12.1 (idfkit 1.3.0)`; environment `ENERGYPLUS_DIR=/usr/local/EnergyPlus-26-2-0 IDFKIT_MCP_MODEL_GRAPH=on`
- tools only the treatment lists: get_hvac_topology, get_object_neighbourhood, get_object_results, rename_node, trace_hvac
- agent version: 2.1.334 (Claude Code)
- EnergyPlus: EnergyPlus, Version 26.2.0-4bd7a1f26f

## Sessions and exclusions

| condition | sessions | completed | turn limit | timeout | infrastructure error | pairs excluded for its infrastructure errors | pairs excluded for a missing session |
|---|---:|---:|---:|---:|---:|---:|---:|
| baseline | 114 | 84 | 30 | 0 | 0 | 0 | 0 |
| treatment | 114 | 86 | 28 | 0 | 0 | 0 | 0 |

Analysed: 114 (task, repeat) pairs scored in both conditions; 0 pairs excluded. A pair is excluded, in both conditions, when either session ended as an infrastructure error (authentication, rate limit, overload, CLI crash, MCP server not connected or without tools, no model turn) after its retries, or is missing. 0 sessions needed a retry. Turn-limit and timeout sessions are the agent's failures: they are counted as not fixed and stay in every statistic.

## Paired differences (treatment minus baseline)

| scope | metric | tasks | baseline | treatment | difference | task-level 95% interval | clustered 95% interval | clusters | |
|---|---|---:|---:|---:|---:|---|---|---:|---|
| overall | fix_rate | 28 | 0.667 | 0.631 | -0.036 | [-0.071, +0.000] | [-0.083, +0.000] | 14 |  |
| overall | tool_calls | 28 | 47.333 | 43.107 | -4.226 | [-7.655, -0.750] | [-8.631, +0.167] | 14 |  |
| overall | response_tokens | 28 | 134118.095 | 123981.631 | -10136.464 | [-18936.219, -1497.094] | [-21146.721, +567.468] | 14 |  |
| overall | unwanted_changes | 28 | 0.393 | 0.321 | -0.071 | [-0.393, +0.190] | [-0.440, +0.214] | 14 |  |
| topology | fix_rate | 16 | 0.667 | 0.646 | -0.021 | [-0.062, +0.000] | [-0.083, +0.000] | 8 |  |
| topology | tool_calls | 16 | 47.208 | 42.000 | -5.208 | [-9.646, -1.167] | [-10.626, -0.250] | 8 |  |
| topology | response_tokens | 16 | 131168.125 | 114482.417 | -16685.708 | [-28251.162, -5300.298] | [-31518.560, -2168.097] | 8 |  |
| topology | unwanted_changes | 16 | 0.312 | 0.312 | -0.000 | [-0.500, +0.396] | [-0.563, +0.417] | 8 |  |
| results | fix_rate | 12 | 0.667 | 0.611 | -0.056 | [-0.139, +0.000] | [-0.139, +0.000] | 6 |  |
| results | tool_calls | 12 | 47.500 | 44.583 | -2.917 | [-8.333, +2.861] | [-9.833, +5.140] | 6 |  |
| results | response_tokens | 12 | 138051.389 | 136647.250 | -1404.139 | [-12629.318, +10501.103] | [-13971.938, +12864.213] | 6 |  |
| results | unwanted_changes | 12 | 0.500 | 0.333 | -0.167 | [-0.556, +0.083] | [-0.639, +0.139] | 6 |  |
| boiler_low_efficiency | fix_rate | 2 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| boiler_low_efficiency | tool_calls | 2 | 34.000 | 32.000 | -2.000 | [-2.333, -1.667] | [-2.333, -1.667] | 1 |  |
| boiler_low_efficiency | response_tokens | 2 | 105115.833 | 112821.333 | +7705.500 | [+4225.333, +11185.667] | [+4225.333, +11185.667] | 1 |  |
| boiler_low_efficiency | unwanted_changes | 2 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| chiller_low_cop | fix_rate | 2 | 1.000 | 0.833 | -0.167 | [-0.333, +0.000] | [-0.333, +0.000] | 1 | descriptive |
| chiller_low_cop | tool_calls | 2 | 40.333 | 43.667 | +3.333 | [-4.000, +10.667] | [-4.000, +10.667] | 1 | descriptive |
| chiller_low_cop | response_tokens | 2 | 160775.667 | 168028.833 | +7253.167 | [-17011.667, +31518.000] | [-17011.667, +31518.000] | 1 | descriptive |
| chiller_low_cop | unwanted_changes | 2 | 0.000 | 0.167 | +0.167 | [+0.000, +0.333] | [+0.000, +0.333] | 1 | descriptive |
| coil_controllers_cross_sensed | fix_rate | 2 | 0.833 | 0.833 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| coil_controllers_cross_sensed | tool_calls | 2 | 56.667 | 44.500 | -12.167 | [-13.000, -11.333] | [-13.000, -11.333] | 1 |  |
| coil_controllers_cross_sensed | response_tokens | 2 | 168944.000 | 149285.167 | -19658.833 | [-24486.333, -14831.333] | [-24486.333, -14831.333] | 1 |  |
| coil_controllers_cross_sensed | unwanted_changes | 2 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| plant_setpoint_managers_exchanged | fix_rate | 2 | 0.500 | 0.500 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| plant_setpoint_managers_exchanged | tool_calls | 2 | 57.667 | 48.833 | -8.833 | [-17.000, -0.667] | [-17.000, -0.667] | 1 |  |
| plant_setpoint_managers_exchanged | response_tokens | 2 | 180519.167 | 140453.167 | -40066.000 | [-40960.667, -39171.333] | [-40960.667, -39171.333] | 1 |  |
| plant_setpoint_managers_exchanged | unwanted_changes | 2 | 0.000 | 0.333 | +0.333 | [+0.000, +0.667] | [+0.000, +0.667] | 1 | descriptive |
| reheat_coil_on_water_heater_loop | fix_rate | 2 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| reheat_coil_on_water_heater_loop | tool_calls | 2 | 53.500 | 52.833 | -0.667 | [-1.000, -0.333] | [-1.000, -0.333] | 1 |  |
| reheat_coil_on_water_heater_loop | response_tokens | 2 | 170273.333 | 188091.500 | +17818.167 | [+11940.000, +23696.333] | [+11940.000, +23696.333] | 1 |  |
| reheat_coil_on_water_heater_loop | unwanted_changes | 2 | 0.500 | 0.333 | -0.167 | [-0.333, +0.000] | [-0.333, +0.000] | 1 | descriptive |
| terminals_cross_connected | fix_rate | 2 | 0.333 | 0.167 | -0.167 | [-0.333, +0.000] | [-0.333, +0.000] | 1 | descriptive |
| terminals_cross_connected | tool_calls | 2 | 63.000 | 67.667 | +4.667 | [-2.333, +11.667] | [-2.333, +11.667] | 1 | descriptive |
| terminals_cross_connected | response_tokens | 2 | 213600.000 | 196435.000 | -17165.000 | [-46671.667, +12341.667] | [-46671.667, +12341.667] | 1 | descriptive |
| terminals_cross_connected | unwanted_changes | 2 | 0.000 | 0.667 | +0.667 | [+0.000, +1.333] | [+0.000, +1.333] | 1 | descriptive |
| water_coil_wrong_plant_side | fix_rate | 2 | 0.667 | 0.667 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| water_coil_wrong_plant_side | tool_calls | 2 | 73.000 | 60.667 | -12.333 | [-26.667, +2.000] | [-26.667, +2.000] | 1 | descriptive |
| water_coil_wrong_plant_side | response_tokens | 2 | 166577.667 | 122361.667 | -44216.000 | [-64242.333, -24189.667] | [-64242.333, -24189.667] | 1 |  |
| water_coil_wrong_plant_side | unwanted_changes | 2 | 2.000 | 1.167 | -0.833 | [-3.000, +1.333] | [-3.000, +1.333] | 1 | descriptive |

The task-level interval resamples tasks as if independent. The clustered interval resamples fault types, then tasks within type (repeats averaged per task first), and is the one every verdict reads.

## Tool calls on pairs solved in both conditions

| scope | pairs | tasks | baseline | treatment | difference | task-level 95% interval | clustered 95% interval | |
|---|---:|---:|---:|---:|---:|---|---|---|
| overall | 50 | 19 | 41.430 | 34.702 | -6.728 | [-10.939, -2.868] | [-12.019, -2.241] |  |
| results | 22 | 9 | 46.500 | 41.259 | -5.241 | [-10.759, +0.111] | [-12.429, +0.717] |  |
| topology | 28 | 10 | 36.867 | 28.800 | -8.067 | [-14.300, -2.733] | [-16.000, -1.857] |  |

Tool calls over all runs (the table above) include sessions that failed or were cut short, so giving up early looks efficient. This table keeps only the (task, repeat) pairs both conditions solved; the gate's tool-call clause reads it, and needs at least 10 pairs.

## Median over tasks of task means

| tasks | condition | median tool calls | median response tokens |
|---|---|---:|---:|
| fault | baseline | 48.8 | 150708.8 |
| fault | treatment | 41.8 | 123880.8 |
| control | baseline | 53.8 | 163849.5 |
| control | treatment | 54.5 | 167858.8 |

## Held-out fault types

| scope | metric | tasks | baseline | treatment | difference | task-level 95% interval | clustered 95% interval | clusters | |
|---|---|---:|---:|---:|---:|---|---|---:|---|
| coil_valve_senses_other_air_loop | fix_rate | 2 | 0.667 | 0.667 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| coil_valve_senses_other_air_loop | tool_calls | 2 | 61.833 | 50.333 | -11.500 | [-17.667, -5.333] | [-17.667, -5.333] | 1 |  |
| coil_valve_senses_other_air_loop | response_tokens | 2 | 177666.333 | 166491.000 | -11175.333 | [-31254.000, +8903.333] | [-31254.000, +8903.333] | 1 | descriptive |
| coil_valve_senses_other_air_loop | unwanted_changes | 2 | 0.000 | 0.167 | +0.167 | [+0.000, +0.333] | [+0.000, +0.333] | 1 | descriptive |
| interior_walls_exposed_outdoors | fix_rate | 2 | 0.167 | 0.000 | -0.167 | [-0.333, +0.000] | [-0.333, +0.000] | 1 | descriptive |
| interior_walls_exposed_outdoors | tool_calls | 2 | 56.000 | 68.167 | +12.167 | [+6.333, +18.000] | [+6.333, +18.000] | 1 |  |
| interior_walls_exposed_outdoors | response_tokens | 2 | 231060.500 | 243230.500 | +12170.000 | [-14022.000, +38362.000] | [-14022.000, +38362.000] | 1 | descriptive |
| interior_walls_exposed_outdoors | unwanted_changes | 2 | 0.333 | 0.000 | -0.333 | [-0.667, +0.000] | [-0.667, +0.000] | 1 | descriptive |
| scheme_uses_other_loops_equipment | fix_rate | 2 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| scheme_uses_other_loops_equipment | tool_calls | 2 | 21.167 | 19.667 | -1.500 | [-1.667, -1.333] | [-1.667, -1.333] | 1 |  |
| scheme_uses_other_loops_equipment | response_tokens | 2 | 39746.167 | 36237.667 | -3508.500 | [-4685.000, -2332.000] | [-4685.000, -2332.000] | 1 |  |
| scheme_uses_other_loops_equipment | unwanted_changes | 2 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| single_zone_resets_crossed | fix_rate | 2 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| single_zone_resets_crossed | tool_calls | 2 | 41.833 | 31.833 | -10.000 | [-15.333, -4.667] | [-15.333, -4.667] | 1 |  |
| single_zone_resets_crossed | response_tokens | 2 | 66208.167 | 54392.500 | -11815.667 | [-24942.000, +1310.667] | [-24942.000, +1310.667] | 1 | descriptive |
| single_zone_resets_crossed | unwanted_changes | 2 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| supply_ducts_crossed | fix_rate | 2 | 0.167 | 0.167 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| supply_ducts_crossed | tool_calls | 2 | 51.000 | 41.500 | -9.500 | [-12.333, -6.667] | [-12.333, -6.667] | 1 |  |
| supply_ducts_crossed | response_tokens | 2 | 87481.833 | 74919.333 | -12562.500 | [-19486.667, -5638.333] | [-19486.667, -5638.333] | 1 |  |
| supply_ducts_crossed | unwanted_changes | 2 | 2.667 | 1.667 | -1.000 | [-2.000, +0.000] | [-2.000, +0.000] | 1 | descriptive |
| terminal_coil_is_unpiped_copy | fix_rate | 2 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| terminal_coil_is_unpiped_copy | tool_calls | 2 | 29.167 | 20.667 | -8.500 | [-15.000, -2.000] | [-15.000, -2.000] | 1 |  |
| terminal_coil_is_unpiped_copy | response_tokens | 2 | 69867.667 | 47945.333 | -21922.333 | [-35848.000, -7996.667] | [-35848.000, -7996.667] | 1 |  |
| terminal_coil_is_unpiped_copy | unwanted_changes | 2 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| unitary_control_zone_on_other_loop | fix_rate | 2 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| unitary_control_zone_on_other_loop | tool_calls | 2 | 23.500 | 21.167 | -2.333 | [-4.333, -0.333] | [-4.333, -0.333] | 1 |  |
| unitary_control_zone_on_other_loop | response_tokens | 2 | 39817.000 | 35049.833 | -4767.167 | [-14368.000, +4833.667] | [-14368.000, +4833.667] | 1 | descriptive |
| unitary_control_zone_on_other_loop | unwanted_changes | 2 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| held_out | fix_rate | 14 | 0.714 | 0.690 | -0.024 | [-0.071, +0.000] | [-0.095, +0.000] | 7 |  |
| held_out | tool_calls | 14 | 40.643 | 36.190 | -4.452 | [-8.905, +0.524] | [-9.952, +2.357] | 7 |  |
| held_out | response_tokens | 14 | 101692.524 | 94038.024 | -7654.500 | [-16700.290, +2257.961] | [-17492.062, +3945.777] | 7 |  |
| held_out | unwanted_changes | 14 | 0.429 | 0.262 | -0.167 | [-0.500, +0.048] | [-0.571, +0.071] | 7 |  |

The task-level interval resamples tasks as if independent. The clustered interval resamples fault types, then tasks within type (repeats averaged per task first), and is the one every verdict reads.

Held out by a blind author, not by date: coil_valve_senses_other_air_loop, scheme_uses_other_loops_equipment, single_zone_resets_crossed, supply_ducts_crossed, terminal_coil_is_unpiped_copy, unitary_control_zone_on_other_loop.

## Controls, authoring and questions

| kind | measure | condition | tasks | runs | rate | skipped runs |
|---|---|---|---:|---:|---:|---:|
| control | false-fix rate (model diff; decides) | baseline | 8 | 24 | 0.333 | 0 |
| control | false-fix rate (model diff; decides) | treatment | 8 | 24 | 0.292 | 0 |
| control | false-fix rate (diff or reported in the final message; secondary) | baseline | 8 | 24 | 0.917 | 0 |
| control | false-fix rate (diff or reported in the final message; secondary) | treatment | 8 | 24 | 0.917 | 0 |
| authoring | success rate | baseline | 2 | 6 | 0.000 | 0 |
| authoring | success rate | treatment | 2 | 6 | 0.000 | 0 |

## Skipped tasks

None.

## SC-008 repeatability

- baseline: range of the overall fix rate across repeat passes: 0.132
- treatment: range of the overall fix rate across repeat passes: 0.105

## SC-009a diagnosis anchoring

Not applicable: no diagnosis tool.

## SC-010a intended tool use

| tool | tasks built for it | tasks where it was used | share |
|---|---:|---:|---:|
| trace_hvac | 10 | 7 | 0.467 |
| get_hvac_topology | 14 | 9 | 0.381 |
| rename_node | 2 | 0 | 0.000 |
| get_object_results | 10 | 9 | 0.633 |
| get_object_neighbourhood | 6 | 5 | 0.722 |

Share: the mean over tasks of the fraction of a task's repeats that called the tool.

## SC-009 verdict

### SC-009 results

| clause | result | figures |
|---|---|---|
| effect size: fix rate +20 points, or 30% fewer tool calls at no lower fix rate | none | difference -0.056, clustered 95% interval [-0.139, +0.000] |
| 30% fewer tool calls at no lower fix rate, on pairs solved in both conditions (at least 10 pairs) | fail | 22 pairs solved in both conditions over 9 tasks: 46.50 to 41.26 calls (-11%), difference -5.241, clustered 95% interval [-12.429, +0.717] |
| clustered 95% interval of the effect excludes zero | no | difference -0.056, clustered 95% interval [-0.139, +0.000] |
| holds at least in direction on held-out fault types (margin 0.05) | yes | fix_rate difference -0.042, clustered 95% interval [-0.167, +0.000]; needs at least -0.05 |
| unwanted changes not inferior (margin 0.10, clustered upper bound) | no | difference -0.167, clustered 95% interval [-0.639, +0.139]; upper bound must be below +0.10 |
| false fixes on controls not inferior (margin 0.10, clustered upper bound) | yes | difference -0.042, clustered 95% interval [-0.167, +0.083]; upper bound must be below +0.10 |
| SC-009a: wrong top-candidate edits not above the baseline's wrong first edits | not decided |  |
| valid: feature-off baseline (same checkout and lock file), not an ablation | yes |  |
| passes | no |  |

### SC-009 topology

| clause | result | figures |
|---|---|---|
| effect size: fix rate +20 points, or 30% fewer tool calls at no lower fix rate | none | difference -0.021, clustered 95% interval [-0.083, +0.000] |
| 30% fewer tool calls at no lower fix rate, on pairs solved in both conditions (at least 10 pairs) | fail | 28 pairs solved in both conditions over 10 tasks: 36.87 to 28.80 calls (-22%), difference -8.067, clustered 95% interval [-16.000, -1.857] |
| clustered 95% interval of the effect excludes zero | no | difference -0.021, clustered 95% interval [-0.083, +0.000] |
| holds at least in direction on held-out fault types (margin 0.05) | yes | fix_rate difference +0.000, clustered 95% interval [+0.000, +0.000]; needs at least -0.05 |
| unwanted changes not inferior (margin 0.10, clustered upper bound) | no | difference -0.000, clustered 95% interval [-0.563, +0.417]; upper bound must be below +0.10 |
| false fixes on controls not inferior (margin 0.10, clustered upper bound) | yes | difference -0.042, clustered 95% interval [-0.167, +0.083]; upper bound must be below +0.10 |
| SC-009a: wrong top-candidate edits not above the baseline's wrong first edits | not decided |  |
| valid: feature-off baseline (same checkout and lock file), not an ablation | yes |  |
| passes | no |  |
