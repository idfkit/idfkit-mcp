# Evaluation run v2-sonnet-nosim

- started: 2026-12-02T23:46:50+00:00
- finished: 2026-12-03T00:45:31+00:00
- runner: `claude -p {prompt} --setting-sources  --tools  --system-prompt You are an assistant that edits EnergyPlus building energy models through the idfkit tools. Work only through those tools. --mcp-config {mcp_config} --strict-mcp-config --allowedTools mcp__idfkit --output-format stream-json --verbose`
- model: claude-sonnet-5-5
- baseline kind: feature_off
- baseline revision: 33464d1, the treatment's checkout and lock file, with IDFKIT_MCP_MODEL_GRAPH=off
- baseline command: `uv run --project /home/user/idfkit-mcp-work idfkit-mcp`
- treatment revision: 33464d1
- treatment command: `uv run --project /home/user/idfkit-mcp-work idfkit-mcp`
- ablation: no
- withheld from both conditions: run_simulation
- repeats: 3
- schedule: (task, repeat) units shuffled and condition order drawn per unit with seed 14, 4 in flight
- cost: $91.07 over 252 sessions, retries included of a budget of $150.00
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
| baseline | 126 | 122 | 4 | 0 | 0 | 0 | 0 |
| treatment | 126 | 122 | 4 | 0 | 0 | 0 | 0 |

Analysed: 126 (task, repeat) pairs scored in both conditions; 0 pairs excluded. A pair is excluded, in both conditions, when either session ended as an infrastructure error (authentication, rate limit, overload, CLI crash, MCP server not connected or without tools, no model turn) after its retries, or is missing. 0 sessions needed a retry. Turn-limit and timeout sessions are the agent's failures: they are counted as not fixed and stay in every statistic.

## Paired differences (treatment minus baseline)

| scope | metric | tasks | baseline | treatment | difference | task-level 95% interval | clustered 95% interval | clusters | |
|---|---|---:|---:|---:|---:|---|---|---:|---|
| overall | fix_rate | 38 | 0.605 | 0.623 | +0.018 | [-0.061, +0.096] | [-0.079, +0.114] | 19 |  |
| overall | tool_calls | 38 | 34.904 | 26.316 | -8.588 | [-12.947, -4.412] | [-14.272, -3.351] | 19 |  |
| overall | response_tokens | 38 | 71972.956 | 58055.412 | -13917.544 | [-22417.356, -6226.752] | [-23952.476, -4949.841] | 19 |  |
| overall | unwanted_changes | 38 | 0.781 | 0.781 | -0.000 | [-0.404, +0.404] | [-0.491, +0.474] | 19 |  |
| topology | fix_rate | 26 | 0.564 | 0.615 | +0.051 | [-0.038, +0.141] | [-0.064, +0.167] | 13 |  |
| topology | tool_calls | 26 | 36.641 | 25.308 | -11.333 | [-16.782, -6.154] | [-18.269, -4.897] | 13 |  |
| topology | response_tokens | 26 | 72085.603 | 55724.256 | -16361.346 | [-27391.546, -6194.139] | [-28477.902, -4386.659] | 13 |  |
| topology | unwanted_changes | 26 | 0.923 | 0.744 | -0.179 | [-0.692, +0.295] | [-0.795, +0.346] | 13 |  |
| results | fix_rate | 12 | 0.694 | 0.639 | -0.056 | [-0.194, +0.056] | [-0.222, +0.083] | 6 |  |
| results | tool_calls | 12 | 31.139 | 28.500 | -2.639 | [-9.028, +3.306] | [-10.028, +3.612] | 6 |  |
| results | response_tokens | 12 | 71728.889 | 63106.250 | -8622.639 | [-20528.491, +455.834] | [-23425.713, +1242.041] | 6 |  |
| results | unwanted_changes | 12 | 0.472 | 0.861 | +0.389 | [-0.083, +1.111] | [-0.111, +1.333] | 6 |  |
| boiler_low_efficiency | fix_rate | 2 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| boiler_low_efficiency | tool_calls | 2 | 9.000 | 9.333 | +0.333 | [-0.667, +1.333] | [-0.667, +1.333] | 1 | descriptive |
| boiler_low_efficiency | response_tokens | 2 | 23817.833 | 26426.000 | +2608.167 | [+2037.333, +3179.000] | [+2037.333, +3179.000] | 1 |  |
| boiler_low_efficiency | unwanted_changes | 2 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| branch_missing_from_list | fix_rate | 2 | 0.833 | 1.000 | +0.167 | [+0.000, +0.333] | [+0.000, +0.333] | 1 | descriptive |
| branch_missing_from_list | tool_calls | 2 | 25.667 | 10.333 | -15.333 | [-21.667, -9.000] | [-21.667, -9.000] | 1 |  |
| branch_missing_from_list | response_tokens | 2 | 39069.000 | 10416.667 | -28652.333 | [-44880.333, -12424.333] | [-44880.333, -12424.333] | 1 |  |
| branch_missing_from_list | unwanted_changes | 2 | 0.167 | 0.000 | -0.167 | [-0.333, +0.000] | [-0.333, +0.000] | 1 | descriptive |
| chiller_low_cop | fix_rate | 2 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| chiller_low_cop | tool_calls | 2 | 9.167 | 7.833 | -1.333 | [-1.333, -1.333] | [-1.333, -1.333] | 1 |  |
| chiller_low_cop | response_tokens | 2 | 21564.500 | 16614.333 | -4950.167 | [-7031.333, -2869.000] | [-7031.333, -2869.000] | 1 |  |
| chiller_low_cop | unwanted_changes | 2 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| coil_controllers_cross_sensed | fix_rate | 2 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| coil_controllers_cross_sensed | tool_calls | 2 | 27.000 | 22.000 | -5.000 | [-11.667, +1.667] | [-11.667, +1.667] | 1 | descriptive |
| coil_controllers_cross_sensed | response_tokens | 2 | 85846.333 | 66252.333 | -19594.000 | [-32248.667, -6939.333] | [-32248.667, -6939.333] | 1 |  |
| coil_controllers_cross_sensed | unwanted_changes | 2 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| outlet_node_typo | fix_rate | 2 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| outlet_node_typo | tool_calls | 2 | 34.333 | 7.500 | -26.833 | [-32.667, -21.000] | [-32.667, -21.000] | 1 |  |
| outlet_node_typo | response_tokens | 2 | 37641.000 | 6763.000 | -30878.000 | [-35964.000, -25792.000] | [-35964.000, -25792.000] | 1 |  |
| outlet_node_typo | unwanted_changes | 2 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| plant_setpoint_managers_exchanged | fix_rate | 2 | 0.667 | 0.500 | -0.167 | [-0.333, +0.000] | [-0.333, +0.000] | 1 | descriptive |
| plant_setpoint_managers_exchanged | tool_calls | 2 | 48.333 | 41.500 | -6.833 | [-15.333, +1.667] | [-15.333, +1.667] | 1 | descriptive |
| plant_setpoint_managers_exchanged | response_tokens | 2 | 126019.667 | 144269.167 | +18249.500 | [+16300.000, +20199.000] | [+16300.000, +20199.000] | 1 |  |
| plant_setpoint_managers_exchanged | unwanted_changes | 2 | 0.000 | 0.167 | +0.167 | [+0.000, +0.333] | [+0.000, +0.333] | 1 | descriptive |
| reheat_coil_on_water_heater_loop | fix_rate | 2 | 0.000 | 0.333 | +0.333 | [+0.000, +0.667] | [+0.000, +0.667] | 1 | descriptive |
| reheat_coil_on_water_heater_loop | tool_calls | 2 | 54.500 | 47.167 | -7.333 | [-17.000, +2.333] | [-17.000, +2.333] | 1 | descriptive |
| reheat_coil_on_water_heater_loop | response_tokens | 2 | 107603.167 | 104485.167 | -3118.000 | [-6400.000, +164.000] | [-6400.000, +164.000] | 1 | descriptive |
| reheat_coil_on_water_heater_loop | unwanted_changes | 2 | 0.500 | 0.500 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| setpoint_on_unused_node | fix_rate | 2 | 0.833 | 1.000 | +0.167 | [+0.000, +0.333] | [+0.000, +0.333] | 1 | descriptive |
| setpoint_on_unused_node | tool_calls | 2 | 39.833 | 13.833 | -26.000 | [-34.667, -17.333] | [-34.667, -17.333] | 1 |  |
| setpoint_on_unused_node | response_tokens | 2 | 44827.833 | 14588.667 | -30239.167 | [-39750.000, -20728.333] | [-39750.000, -20728.333] | 1 |  |
| setpoint_on_unused_node | unwanted_changes | 2 | 0.333 | 0.000 | -0.333 | [-0.667, +0.000] | [-0.667, +0.000] | 1 | descriptive |
| swapped_inlet_outlet | fix_rate | 2 | 0.833 | 1.000 | +0.167 | [+0.000, +0.333] | [+0.000, +0.333] | 1 | descriptive |
| swapped_inlet_outlet | tool_calls | 2 | 42.000 | 9.000 | -33.000 | [-44.333, -21.667] | [-44.333, -21.667] | 1 |  |
| swapped_inlet_outlet | response_tokens | 2 | 45554.833 | 9972.167 | -35582.667 | [-44623.000, -26542.333] | [-44623.000, -26542.333] | 1 |  |
| swapped_inlet_outlet | unwanted_changes | 2 | 1.667 | 0.000 | -1.667 | [-3.333, +0.000] | [-3.333, +0.000] | 1 | descriptive |
| terminal_outlet_not_zone_inlet | fix_rate | 2 | 0.833 | 1.000 | +0.167 | [+0.000, +0.333] | [+0.000, +0.333] | 1 | descriptive |
| terminal_outlet_not_zone_inlet | tool_calls | 2 | 27.667 | 17.167 | -10.500 | [-16.333, -4.667] | [-16.333, -4.667] | 1 |  |
| terminal_outlet_not_zone_inlet | response_tokens | 2 | 28780.000 | 18049.500 | -10730.500 | [-18321.000, -3140.000] | [-18321.000, -3140.000] | 1 |  |
| terminal_outlet_not_zone_inlet | unwanted_changes | 2 | 1.833 | 0.000 | -1.833 | [-3.333, -0.333] | [-3.333, -0.333] | 1 |  |
| terminals_cross_connected | fix_rate | 2 | 0.333 | 0.333 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| terminals_cross_connected | tool_calls | 2 | 56.167 | 43.333 | -12.833 | [-26.333, +0.667] | [-26.333, +0.667] | 1 | descriptive |
| terminals_cross_connected | response_tokens | 2 | 179652.833 | 145825.500 | -33827.333 | [-96081.667, +28427.000] | [-96081.667, +28427.000] | 1 | descriptive |
| terminals_cross_connected | unwanted_changes | 2 | 0.833 | 1.000 | +0.167 | [-0.333, +0.667] | [-0.333, +0.667] | 1 | descriptive |
| water_coil_wrong_plant_side | fix_rate | 2 | 0.000 | 0.333 | +0.333 | [+0.333, +0.333] | [+0.333, +0.333] | 1 |  |
| water_coil_wrong_plant_side | tool_calls | 2 | 18.333 | 23.833 | +5.500 | [+4.333, +6.667] | [+4.333, +6.667] | 1 |  |
| water_coil_wrong_plant_side | response_tokens | 2 | 30597.000 | 33713.167 | +3116.167 | [-583.000, +6815.333] | [-583.000, +6815.333] | 1 | descriptive |
| water_coil_wrong_plant_side | unwanted_changes | 2 | 4.500 | 4.500 | +0.000 | [-3.000, +3.000] | [-3.000, +3.000] | 1 | descriptive |

The task-level interval resamples tasks as if independent. The clustered interval resamples fault types, then tasks within type (repeats averaged per task first), and is the one every verdict reads.

## Tool calls on pairs solved in both conditions

| scope | pairs | tasks | baseline | treatment | difference | task-level 95% interval | clustered 95% interval | |
|---|---:|---:|---:|---:|---:|---|---|---|
| overall | 60 | 24 | 31.681 | 21.229 | -10.451 | [-16.306, -5.097] | [-17.771, -3.349] |  |
| results | 22 | 9 | 27.000 | 25.667 | -1.333 | [-6.519, +2.926] | [-7.333, +3.185] |  |
| topology | 38 | 15 | 34.489 | 18.567 | -15.922 | [-23.067, -8.978] | [-24.198, -6.694] |  |

Tool calls over all runs (the table above) include sessions that failed or were cut short, so giving up early looks efficient. This table keeps only the (task, repeat) pairs both conditions solved; the gate's tool-call clause reads it, and needs at least 10 pairs.

## Median over tasks of task means

| tasks | condition | median tool calls | median response tokens |
|---|---|---:|---:|
| fault | baseline | 29.7 | 49488.7 |
| fault | treatment | 21.3 | 35083.7 |
| control | baseline | 16.3 | 21170.5 |
| control | treatment | 18.0 | 25020.5 |

## Held-out fault types

| scope | metric | tasks | baseline | treatment | difference | task-level 95% interval | clustered 95% interval | clusters | |
|---|---|---:|---:|---:|---:|---|---|---:|---|
| coil_valve_senses_other_air_loop | fix_rate | 2 | 0.333 | 0.500 | +0.167 | [+0.000, +0.333] | [+0.000, +0.333] | 1 | descriptive |
| coil_valve_senses_other_air_loop | tool_calls | 2 | 48.333 | 36.167 | -12.167 | [-22.667, -1.667] | [-22.667, -1.667] | 1 |  |
| coil_valve_senses_other_air_loop | response_tokens | 2 | 90951.333 | 74649.167 | -16302.167 | [-36141.333, +3537.000] | [-36141.333, +3537.000] | 1 | descriptive |
| coil_valve_senses_other_air_loop | unwanted_changes | 2 | 0.667 | 0.500 | -0.167 | [-0.333, +0.000] | [-0.333, +0.000] | 1 | descriptive |
| interior_walls_exposed_outdoors | fix_rate | 2 | 0.333 | 0.167 | -0.167 | [-0.333, +0.000] | [-0.333, +0.000] | 1 | descriptive |
| interior_walls_exposed_outdoors | tool_calls | 2 | 65.500 | 62.167 | -3.333 | [-24.667, +18.000] | [-24.667, +18.000] | 1 | descriptive |
| interior_walls_exposed_outdoors | response_tokens | 2 | 213959.667 | 181988.833 | -31970.833 | [-60766.000, -3175.667] | [-60766.000, -3175.667] | 1 |  |
| interior_walls_exposed_outdoors | unwanted_changes | 2 | 1.167 | 3.000 | +1.833 | [-0.333, +4.000] | [-0.333, +4.000] | 1 | descriptive |
| scheme_uses_other_loops_equipment | fix_rate | 2 | 0.167 | 0.000 | -0.167 | [-0.333, +0.000] | [-0.333, +0.000] | 1 | descriptive |
| scheme_uses_other_loops_equipment | tool_calls | 2 | 35.833 | 32.000 | -3.833 | [-16.667, +9.000] | [-16.667, +9.000] | 1 | descriptive |
| scheme_uses_other_loops_equipment | response_tokens | 2 | 80061.833 | 58300.500 | -21761.333 | [-62051.333, +18528.667] | [-62051.333, +18528.667] | 1 | descriptive |
| scheme_uses_other_loops_equipment | unwanted_changes | 2 | 0.500 | 1.167 | +0.667 | [+0.333, +1.000] | [+0.333, +1.000] | 1 |  |
| single_zone_resets_crossed | fix_rate | 2 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| single_zone_resets_crossed | tool_calls | 2 | 17.833 | 19.833 | +2.000 | [+1.000, +3.000] | [+1.000, +3.000] | 1 |  |
| single_zone_resets_crossed | response_tokens | 2 | 26434.000 | 30561.500 | +4127.500 | [+3650.333, +4604.667] | [+3650.333, +4604.667] | 1 |  |
| single_zone_resets_crossed | unwanted_changes | 2 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| supply_ducts_crossed | fix_rate | 2 | 0.500 | 0.167 | -0.333 | [-0.667, +0.000] | [-0.667, +0.000] | 1 | descriptive |
| supply_ducts_crossed | tool_calls | 2 | 37.000 | 35.667 | -1.333 | [-7.667, +5.000] | [-7.667, +5.000] | 1 | descriptive |
| supply_ducts_crossed | response_tokens | 2 | 53646.000 | 48397.667 | -5248.333 | [-9247.000, -1249.667] | [-9247.000, -1249.667] | 1 |  |
| supply_ducts_crossed | unwanted_changes | 2 | 1.000 | 1.667 | +0.667 | [+0.000, +1.333] | [+0.000, +1.333] | 1 | descriptive |
| terminal_coil_is_unpiped_copy | fix_rate | 2 | 0.167 | 0.000 | -0.167 | [-0.333, +0.000] | [-0.333, +0.000] | 1 | descriptive |
| terminal_coil_is_unpiped_copy | tool_calls | 2 | 50.333 | 44.833 | -5.500 | [-12.000, +1.000] | [-12.000, +1.000] | 1 | descriptive |
| terminal_coil_is_unpiped_copy | response_tokens | 2 | 110315.167 | 94119.667 | -16195.500 | [-33788.000, +1397.000] | [-33788.000, +1397.000] | 1 | descriptive |
| terminal_coil_is_unpiped_copy | unwanted_changes | 2 | 0.500 | 0.333 | -0.167 | [-0.333, +0.000] | [-0.333, +0.000] | 1 | descriptive |
| unitary_control_zone_on_other_loop | fix_rate | 2 | 0.667 | 0.500 | -0.167 | [-0.333, +0.000] | [-0.333, +0.000] | 1 | descriptive |
| unitary_control_zone_on_other_loop | tool_calls | 2 | 16.333 | 16.500 | +0.167 | [-1.333, +1.667] | [-1.333, +1.667] | 1 | descriptive |
| unitary_control_zone_on_other_loop | response_tokens | 2 | 21144.167 | 17659.833 | -3484.333 | [-7647.667, +679.000] | [-7647.667, +679.000] | 1 | descriptive |
| unitary_control_zone_on_other_loop | unwanted_changes | 2 | 1.167 | 2.000 | +0.833 | [+0.667, +1.000] | [+0.667, +1.000] | 1 |  |
| held_out | fix_rate | 14 | 0.452 | 0.333 | -0.119 | [-0.262, +0.000] | [-0.262, +0.024] | 7 |  |
| held_out | tool_calls | 14 | 38.738 | 35.310 | -3.429 | [-9.667, +2.524] | [-10.024, +2.714] | 7 |  |
| held_out | response_tokens | 14 | 85216.024 | 72239.595 | -12976.429 | [-26482.298, -1384.914] | [-28171.213, -640.887] | 7 |  |
| held_out | unwanted_changes | 14 | 0.714 | 1.238 | +0.524 | [+0.048, +1.167] | [-0.000, +1.310] | 7 |  |

The task-level interval resamples tasks as if independent. The clustered interval resamples fault types, then tasks within type (repeats averaged per task first), and is the one every verdict reads.

Held out by a blind author, not by date: coil_valve_senses_other_air_loop, scheme_uses_other_loops_equipment, single_zone_resets_crossed, supply_ducts_crossed, terminal_coil_is_unpiped_copy, unitary_control_zone_on_other_loop.

## Controls, authoring and questions

| kind | measure | condition | tasks | runs | rate | skipped runs |
|---|---|---|---:|---:|---:|---:|
| control | false-fix rate (model diff; decides) | baseline | 2 | 6 | 0.000 | 0 |
| control | false-fix rate (model diff; decides) | treatment | 2 | 6 | 0.333 | 0 |
| control | false-fix rate (diff or reported in the final message; secondary) | baseline | 2 | 6 | 0.167 | 0 |
| control | false-fix rate (diff or reported in the final message; secondary) | treatment | 2 | 6 | 0.667 | 0 |
| authoring | success rate | baseline | 2 | 6 | 0.500 | 0 |
| authoring | success rate | treatment | 2 | 6 | 0.833 | 0 |

## Skipped tasks

None.

## SC-008 repeatability

- baseline: range of the overall fix rate across repeat passes: 0.095
- treatment: range of the overall fix rate across repeat passes: 0.024

## SC-009a diagnosis anchoring

Not applicable: no diagnosis tool.

## SC-010a intended tool use

| tool | tasks built for it | tasks where it was used | share |
|---|---:|---:|---:|
| trace_hvac | 18 | 3 | 0.093 |
| get_hvac_topology | 16 | 7 | 0.292 |
| rename_node | 4 | 1 | 0.167 |
| get_object_results | 10 | 5 | 0.267 |
| get_object_neighbourhood | 8 | 6 | 0.542 |

Share: the mean over tasks of the fraction of a task's repeats that called the tool.

## SC-009 verdict

### SC-009 results

| clause | result | figures |
|---|---|---|
| effect size: fix rate +20 points, or 30% fewer tool calls at no lower fix rate | none | difference -0.056, clustered 95% interval [-0.222, +0.083] |
| 30% fewer tool calls at no lower fix rate, on pairs solved in both conditions (at least 10 pairs) | fail | 22 pairs solved in both conditions over 9 tasks: 27.00 to 25.67 calls (-5%), difference -1.333, clustered 95% interval [-7.333, +3.185] |
| clustered 95% interval of the effect excludes zero | no | difference -0.056, clustered 95% interval [-0.222, +0.083] |
| holds at least in direction on held-out fault types (margin 0.05) | no | fix_rate difference -0.083, clustered 95% interval [-0.333, +0.125]; needs at least -0.05 |
| unwanted changes not inferior (margin 0.10, clustered upper bound) | no | difference +0.389, clustered 95% interval [-0.111, +1.333]; upper bound must be below +0.10 |
| false fixes on controls not inferior (margin 0.10, clustered upper bound) | no | difference +0.333, clustered 95% interval [+0.000, +0.667]; upper bound must be below +0.10 |
| SC-009a: wrong top-candidate edits not above the baseline's wrong first edits | not decided |  |
| valid: feature-off baseline (same checkout and lock file), not an ablation | yes |  |
| passes | no |  |

### SC-009 topology

| clause | result | figures |
|---|---|---|
| effect size: fix rate +20 points, or 30% fewer tool calls at no lower fix rate | tool_calls | difference +0.051, clustered 95% interval [-0.064, +0.167] |
| 30% fewer tool calls at no lower fix rate, on pairs solved in both conditions (at least 10 pairs) | pass | 38 pairs solved in both conditions over 15 tasks: 34.49 to 18.57 calls (-46%), difference -15.922, clustered 95% interval [-24.198, -6.694] |
| clustered 95% interval of the effect excludes zero | yes | difference +0.051, clustered 95% interval [-0.064, +0.167] |
| holds at least in direction on held-out fault types (margin 0.05) | yes | tool_calls difference -3.056, clustered 95% interval [-10.833, +3.611]; needs at most +5% of the baseline mean |
| unwanted changes not inferior (margin 0.10, clustered upper bound) | no | difference -0.179, clustered 95% interval [-0.795, +0.346]; upper bound must be below +0.10 |
| false fixes on controls not inferior (margin 0.10, clustered upper bound) | no | difference +0.333, clustered 95% interval [+0.000, +0.667]; upper bound must be below +0.10 |
| SC-009a: wrong top-candidate edits not above the baseline's wrong first edits | not decided |  |
| valid: feature-off baseline (same checkout and lock file), not an ablation | yes |  |
| passes | no |  |
