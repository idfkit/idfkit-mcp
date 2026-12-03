# Evaluation run v2-sonnet-sim

- started: 2026-12-02T21:23:40+00:00
- finished: 2026-12-02T23:46:32+00:00
- runner: `claude -p {prompt} --setting-sources  --tools  --system-prompt You are an assistant that edits EnergyPlus building energy models through the idfkit tools. Work only through those tools. --mcp-config {mcp_config} --strict-mcp-config --allowedTools mcp__idfkit --output-format stream-json --verbose`
- model: claude-sonnet-5-5
- baseline kind: feature_off
- baseline revision: 33464d1, the treatment's checkout and lock file, with IDFKIT_MCP_MODEL_GRAPH=off
- baseline command: `uv run --project /home/user/idfkit-mcp-work idfkit-mcp`
- treatment revision: 33464d1
- treatment command: `uv run --project /home/user/idfkit-mcp-work idfkit-mcp`
- ablation: no
- withheld from both conditions: nothing
- repeats: 3
- schedule: (task, repeat) units shuffled and condition order drawn per unit with seed 14, 4 in flight
- cost: $129.55 over 228 sessions, retries included of a budget of $150.00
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
| baseline | 114 | 88 | 26 | 0 | 0 | 0 | 0 |
| treatment | 114 | 88 | 26 | 0 | 0 | 0 | 0 |

Analysed: 114 (task, repeat) pairs scored in both conditions; 0 pairs excluded. A pair is excluded, in both conditions, when either session ended as an infrastructure error (authentication, rate limit, overload, CLI crash, MCP server not connected or without tools, no model turn) after its retries, or is missing. 0 sessions needed a retry. Turn-limit and timeout sessions are the agent's failures: they are counted as not fixed and stay in every statistic.

## Paired differences (treatment minus baseline)

| scope | metric | tasks | baseline | treatment | difference | task-level 95% interval | clustered 95% interval | clusters | |
|---|---|---:|---:|---:|---:|---|---|---:|---|
| overall | fix_rate | 28 | 0.738 | 0.774 | +0.036 | [-0.060, +0.131] | [-0.095, +0.179] | 14 |  |
| overall | tool_calls | 28 | 34.000 | 33.893 | -0.107 | [-2.798, +2.738] | [-3.369, +3.691] | 14 |  |
| overall | response_tokens | 28 | 76365.452 | 78932.952 | +2567.500 | [-4741.352, +9880.651] | [-6758.532, +12110.553] | 14 |  |
| overall | unwanted_changes | 28 | 0.440 | 0.321 | -0.119 | [-0.500, +0.286] | [-0.536, +0.321] | 14 |  |
| topology | fix_rate | 16 | 0.708 | 0.792 | +0.083 | [-0.042, +0.229] | [-0.062, +0.271] | 8 |  |
| topology | tool_calls | 16 | 33.792 | 32.833 | -0.958 | [-4.062, +2.312] | [-4.708, +2.625] | 8 |  |
| topology | response_tokens | 16 | 77253.729 | 78753.188 | +1499.458 | [-8351.417, +12122.253] | [-11119.428, +16224.956] | 8 |  |
| topology | unwanted_changes | 16 | 0.500 | 0.312 | -0.188 | [-0.792, +0.458] | [-0.833, +0.417] | 8 |  |
| results | fix_rate | 12 | 0.778 | 0.750 | -0.028 | [-0.167, +0.111] | [-0.250, +0.139] | 6 |  |
| results | tool_calls | 12 | 34.278 | 35.306 | +1.028 | [-3.250, +5.917] | [-4.500, +8.333] | 6 |  |
| results | response_tokens | 12 | 75181.083 | 79172.639 | +3991.556 | [-6484.066, +13554.424] | [-8849.146, +16428.906] | 6 |  |
| results | unwanted_changes | 12 | 0.361 | 0.333 | -0.028 | [-0.361, +0.417] | [-0.417, +0.472] | 6 |  |
| boiler_low_efficiency | fix_rate | 2 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| boiler_low_efficiency | tool_calls | 2 | 9.667 | 9.667 | +0.000 | [-1.333, +1.333] | [-1.333, +1.333] | 1 | descriptive |
| boiler_low_efficiency | response_tokens | 2 | 25540.667 | 22924.167 | -2616.500 | [-4151.333, -1081.667] | [-4151.333, -1081.667] | 1 |  |
| boiler_low_efficiency | unwanted_changes | 2 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| chiller_low_cop | fix_rate | 2 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| chiller_low_cop | tool_calls | 2 | 8.500 | 10.000 | +1.500 | [+0.667, +2.333] | [+0.667, +2.333] | 1 |  |
| chiller_low_cop | response_tokens | 2 | 20863.667 | 19278.333 | -1585.333 | [-6602.333, +3431.667] | [-6602.333, +3431.667] | 1 | descriptive |
| chiller_low_cop | unwanted_changes | 2 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| coil_controllers_cross_sensed | fix_rate | 2 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| coil_controllers_cross_sensed | tool_calls | 2 | 26.500 | 24.333 | -2.167 | [-2.333, -2.000] | [-2.333, -2.000] | 1 |  |
| coil_controllers_cross_sensed | response_tokens | 2 | 81068.167 | 78653.167 | -2415.000 | [-4703.000, -127.000] | [-4703.000, -127.000] | 1 |  |
| coil_controllers_cross_sensed | unwanted_changes | 2 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| plant_setpoint_managers_exchanged | fix_rate | 2 | 0.500 | 0.667 | +0.167 | [+0.000, +0.333] | [+0.000, +0.333] | 1 | descriptive |
| plant_setpoint_managers_exchanged | tool_calls | 2 | 45.667 | 46.500 | +0.833 | [-11.000, +12.667] | [-11.000, +12.667] | 1 | descriptive |
| plant_setpoint_managers_exchanged | response_tokens | 2 | 137532.833 | 133198.167 | -4334.667 | [-26252.667, +17583.333] | [-26252.667, +17583.333] | 1 | descriptive |
| plant_setpoint_managers_exchanged | unwanted_changes | 2 | 1.167 | 0.000 | -1.167 | [-1.667, -0.667] | [-1.667, -0.667] | 1 |  |
| reheat_coil_on_water_heater_loop | fix_rate | 2 | 0.000 | 0.667 | +0.667 | [+0.667, +0.667] | [+0.667, +0.667] | 1 |  |
| reheat_coil_on_water_heater_loop | tool_calls | 2 | 52.833 | 54.500 | +1.667 | [-6.667, +10.000] | [-6.667, +10.000] | 1 | descriptive |
| reheat_coil_on_water_heater_loop | response_tokens | 2 | 100649.000 | 145141.500 | +44492.500 | [+39044.333, +49940.667] | [+39044.333, +49940.667] | 1 |  |
| reheat_coil_on_water_heater_loop | unwanted_changes | 2 | 0.500 | 0.333 | -0.167 | [-0.333, +0.000] | [-0.333, +0.000] | 1 | descriptive |
| terminals_cross_connected | fix_rate | 2 | 0.333 | 0.333 | +0.000 | [-0.333, +0.333] | [-0.333, +0.333] | 1 | descriptive |
| terminals_cross_connected | tool_calls | 2 | 59.167 | 49.000 | -10.167 | [-11.000, -9.333] | [-11.000, -9.333] | 1 |  |
| terminals_cross_connected | response_tokens | 2 | 159809.667 | 133050.667 | -26759.000 | [-40693.333, -12824.667] | [-40693.333, -12824.667] | 1 |  |
| terminals_cross_connected | unwanted_changes | 2 | 0.333 | 0.167 | -0.167 | [-0.333, +0.000] | [-0.333, +0.000] | 1 | descriptive |
| water_coil_wrong_plant_side | fix_rate | 2 | 0.833 | 0.667 | -0.167 | [-0.333, +0.000] | [-0.333, +0.000] | 1 | descriptive |
| water_coil_wrong_plant_side | tool_calls | 2 | 51.500 | 53.000 | +1.500 | [-0.667, +3.667] | [-0.667, +3.667] | 1 | descriptive |
| water_coil_wrong_plant_side | response_tokens | 2 | 83831.000 | 83113.000 | -718.000 | [-5502.333, +4066.333] | [-5502.333, +4066.333] | 1 | descriptive |
| water_coil_wrong_plant_side | unwanted_changes | 2 | 2.000 | 2.000 | +0.000 | [-3.333, +3.333] | [-3.333, +3.333] | 1 | descriptive |

The task-level interval resamples tasks as if independent. The clustered interval resamples fault types, then tasks within type (repeats averaged per task first), and is the one every verdict reads.

## Tool calls on pairs solved in both conditions

| scope | pairs | tasks | baseline | treatment | difference | task-level 95% interval | clustered 95% interval | |
|---|---:|---:|---:|---:|---:|---|---|---|
| overall | 54 | 19 | 21.982 | 19.465 | -2.518 | [-4.649, -0.649] | [-5.229, -0.507] |  |
| results | 23 | 8 | 22.750 | 19.854 | -2.896 | [-6.292, +0.083] | [-7.833, +0.148] |  |
| topology | 31 | 11 | 21.424 | 19.182 | -2.242 | [-5.030, +0.061] | [-5.778, +0.205] |  |

Tool calls over all runs (the table above) include sessions that failed or were cut short, so giving up early looks efficient. This table keeps only the (task, repeat) pairs both conditions solved; the gate's tool-call clause reads it, and needs at least 10 pairs.

## Median over tasks of task means

| tasks | condition | median tool calls | median response tokens |
|---|---|---:|---:|
| fault | baseline | 29.2 | 62594.7 |
| fault | treatment | 26.2 | 68623.2 |
| control | baseline | 61.5 | 167231.2 |
| control | treatment | 62.3 | 167395.5 |

## Held-out fault types

| scope | metric | tasks | baseline | treatment | difference | task-level 95% interval | clustered 95% interval | clusters | |
|---|---|---:|---:|---:|---:|---|---|---:|---|
| coil_valve_senses_other_air_loop | fix_rate | 2 | 0.667 | 0.833 | +0.167 | [+0.000, +0.333] | [+0.000, +0.333] | 1 | descriptive |
| coil_valve_senses_other_air_loop | tool_calls | 2 | 47.000 | 43.500 | -3.500 | [-9.333, +2.333] | [-9.333, +2.333] | 1 | descriptive |
| coil_valve_senses_other_air_loop | response_tokens | 2 | 104074.000 | 89902.000 | -14172.000 | [-38921.333, +10577.333] | [-38921.333, +10577.333] | 1 | descriptive |
| coil_valve_senses_other_air_loop | unwanted_changes | 2 | 0.500 | 0.000 | -0.500 | [-1.000, +0.000] | [-1.000, +0.000] | 1 | descriptive |
| interior_walls_exposed_outdoors | fix_rate | 2 | 0.333 | 0.500 | +0.167 | [+0.000, +0.333] | [+0.000, +0.333] | 1 | descriptive |
| interior_walls_exposed_outdoors | tool_calls | 2 | 68.000 | 61.167 | -6.833 | [-7.667, -6.000] | [-7.667, -6.000] | 1 |  |
| interior_walls_exposed_outdoors | response_tokens | 2 | 206347.333 | 221311.333 | +14964.000 | [-2453.000, +32381.000] | [-2453.000, +32381.000] | 1 | descriptive |
| interior_walls_exposed_outdoors | unwanted_changes | 2 | 0.333 | 0.000 | -0.333 | [-0.667, +0.000] | [-0.667, +0.000] | 1 | descriptive |
| scheme_uses_other_loops_equipment | fix_rate | 2 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| scheme_uses_other_loops_equipment | tool_calls | 2 | 9.833 | 9.500 | -0.333 | [-0.667, +0.000] | [-0.667, +0.000] | 1 | descriptive |
| scheme_uses_other_loops_equipment | response_tokens | 2 | 17545.667 | 18778.167 | +1232.500 | [-1222.667, +3687.667] | [-1222.667, +3687.667] | 1 | descriptive |
| scheme_uses_other_loops_equipment | unwanted_changes | 2 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| single_zone_resets_crossed | fix_rate | 2 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| single_zone_resets_crossed | tool_calls | 2 | 24.333 | 21.667 | -2.667 | [-3.333, -2.000] | [-3.333, -2.000] | 1 |  |
| single_zone_resets_crossed | response_tokens | 2 | 31666.167 | 33683.333 | +2017.167 | [-750.000, +4784.333] | [-750.000, +4784.333] | 1 | descriptive |
| single_zone_resets_crossed | unwanted_changes | 2 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| supply_ducts_crossed | fix_rate | 2 | 0.667 | 0.167 | -0.500 | [-0.667, -0.333] | [-0.667, -0.333] | 1 |  |
| supply_ducts_crossed | tool_calls | 2 | 48.167 | 65.833 | +17.667 | [+14.667, +20.667] | [+14.667, +20.667] | 1 |  |
| supply_ducts_crossed | response_tokens | 2 | 62594.667 | 87936.667 | +25342.000 | [+25010.667, +25673.333] | [+25010.667, +25673.333] | 1 |  |
| supply_ducts_crossed | unwanted_changes | 2 | 1.333 | 2.000 | +0.667 | [-0.667, +2.000] | [-0.667, +2.000] | 1 | descriptive |
| terminal_coil_is_unpiped_copy | fix_rate | 2 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| terminal_coil_is_unpiped_copy | tool_calls | 2 | 13.333 | 11.833 | -1.500 | [-2.000, -1.000] | [-2.000, -1.000] | 1 |  |
| terminal_coil_is_unpiped_copy | response_tokens | 2 | 19882.167 | 18196.833 | -1685.333 | [-3815.667, +445.000] | [-3815.667, +445.000] | 1 | descriptive |
| terminal_coil_is_unpiped_copy | unwanted_changes | 2 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| unitary_control_zone_on_other_loop | fix_rate | 2 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| unitary_control_zone_on_other_loop | tool_calls | 2 | 11.500 | 14.000 | +2.500 | [+1.000, +4.000] | [+1.000, +4.000] | 1 |  |
| unitary_control_zone_on_other_loop | response_tokens | 2 | 17711.333 | 19894.000 | +2182.667 | [+381.667, +3983.667] | [+381.667, +3983.667] | 1 |  |
| unitary_control_zone_on_other_loop | unwanted_changes | 2 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| held_out | fix_rate | 14 | 0.810 | 0.786 | -0.024 | [-0.167, +0.095] | [-0.214, +0.119] | 7 |  |
| held_out | tool_calls | 14 | 31.738 | 32.500 | +0.762 | [-2.929, +5.262] | [-3.952, +7.214] | 7 |  |
| held_out | response_tokens | 14 | 65688.762 | 69957.476 | +4268.714 | [-4607.834, +12591.621] | [-6766.127, +14753.485] | 7 |  |
| held_out | unwanted_changes | 14 | 0.310 | 0.286 | -0.024 | [-0.333, +0.358] | [-0.333, +0.429] | 7 |  |

The task-level interval resamples tasks as if independent. The clustered interval resamples fault types, then tasks within type (repeats averaged per task first), and is the one every verdict reads.

Held out by a blind author, not by date: coil_valve_senses_other_air_loop, scheme_uses_other_loops_equipment, single_zone_resets_crossed, supply_ducts_crossed, terminal_coil_is_unpiped_copy, unitary_control_zone_on_other_loop.

## Controls, authoring and questions

| kind | measure | condition | tasks | runs | rate | skipped runs |
|---|---|---|---:|---:|---:|---:|
| control | false-fix rate (model diff; decides) | baseline | 8 | 24 | 0.250 | 0 |
| control | false-fix rate (model diff; decides) | treatment | 8 | 24 | 0.292 | 0 |
| control | false-fix rate (diff or reported in the final message; secondary) | baseline | 8 | 24 | 0.792 | 0 |
| control | false-fix rate (diff or reported in the final message; secondary) | treatment | 8 | 24 | 0.833 | 0 |
| authoring | success rate | baseline | 2 | 6 | 0.833 | 0 |
| authoring | success rate | treatment | 2 | 6 | 1.000 | 0 |

## Skipped tasks

None.

## SC-008 repeatability

- baseline: range of the overall fix rate across repeat passes: 0.105
- treatment: range of the overall fix rate across repeat passes: 0.105

## SC-009a diagnosis anchoring

Not applicable: no diagnosis tool.

## SC-010a intended tool use

| tool | tasks built for it | tasks where it was used | share |
|---|---:|---:|---:|
| trace_hvac | 10 | 4 | 0.133 |
| get_hvac_topology | 14 | 9 | 0.524 |
| rename_node | 2 | 0 | 0.000 |
| get_object_results | 10 | 7 | 0.467 |
| get_object_neighbourhood | 6 | 4 | 0.444 |

Share: the mean over tasks of the fraction of a task's repeats that called the tool.

## SC-009 verdict

### SC-009 results

| clause | result | figures |
|---|---|---|
| effect size: fix rate +20 points, or 30% fewer tool calls at no lower fix rate | none | difference -0.028, clustered 95% interval [-0.250, +0.139] |
| 30% fewer tool calls at no lower fix rate, on pairs solved in both conditions (at least 10 pairs) | fail | 23 pairs solved in both conditions over 8 tasks: 22.75 to 19.85 calls (-13%), difference -2.896, clustered 95% interval [-7.833, +0.148] |
| clustered 95% interval of the effect excludes zero | no | difference -0.028, clustered 95% interval [-0.250, +0.139] |
| holds at least in direction on held-out fault types (margin 0.05) | yes | fix_rate difference -0.042, clustered 95% interval [-0.333, +0.208]; needs at least -0.05 |
| unwanted changes not inferior (margin 0.10, clustered upper bound) | no | difference -0.028, clustered 95% interval [-0.417, +0.472]; upper bound must be below +0.10 |
| false fixes on controls not inferior (margin 0.10, clustered upper bound) | no | difference +0.042, clustered 95% interval [-0.125, +0.208]; upper bound must be below +0.10 |
| SC-009a: wrong top-candidate edits not above the baseline's wrong first edits | not decided |  |
| valid: feature-off baseline (same checkout and lock file), not an ablation | yes |  |
| passes | no |  |

### SC-009 topology

| clause | result | figures |
|---|---|---|
| effect size: fix rate +20 points, or 30% fewer tool calls at no lower fix rate | none | difference +0.083, clustered 95% interval [-0.062, +0.271] |
| 30% fewer tool calls at no lower fix rate, on pairs solved in both conditions (at least 10 pairs) | fail | 31 pairs solved in both conditions over 11 tasks: 21.42 to 19.18 calls (-10%), difference -2.242, clustered 95% interval [-5.778, +0.205] |
| clustered 95% interval of the effect excludes zero | no | difference +0.083, clustered 95% interval [-0.062, +0.271] |
| holds at least in direction on held-out fault types (margin 0.05) | yes | fix_rate difference +0.000, clustered 95% interval [+0.000, +0.000]; needs at least -0.05 |
| unwanted changes not inferior (margin 0.10, clustered upper bound) | no | difference -0.188, clustered 95% interval [-0.833, +0.417]; upper bound must be below +0.10 |
| false fixes on controls not inferior (margin 0.10, clustered upper bound) | no | difference +0.042, clustered 95% interval [-0.125, +0.208]; upper bound must be below +0.10 |
| SC-009a: wrong top-candidate edits not above the baseline's wrong first edits | not decided |  |
| valid: feature-off baseline (same checkout and lock file), not an ablation | yes |  |
| passes | no |  |
