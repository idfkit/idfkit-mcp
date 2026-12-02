# Evaluation run full-1

- started: 2026-12-02T17:50:53+00:00
- finished: 2026-12-02T19:38:25+00:00
- runner: `claude -p {prompt} --setting-sources  --tools  --system-prompt You are an assistant that edits EnergyPlus building energy models through the idfkit tools. Work only through those tools. --mcp-config {mcp_config} --strict-mcp-config --allowedTools mcp__idfkit --output-format stream-json --verbose`
- model: claude-sonnet-5-5
- baseline kind: feature_off
- baseline revision: 56f1c5b, the treatment's checkout and lock file, with IDFKIT_MCP_MODEL_GRAPH=off
- baseline command: `uv run --project /home/user/idfkit-mcp-work idfkit-mcp`
- treatment revision: 56f1c5b
- treatment command: `uv run --project /home/user/idfkit-mcp-work idfkit-mcp`
- ablation: no
- repeats: 3
- schedule: (task, repeat) units shuffled and condition order drawn per unit with seed 14, 4 in flight
- cost: $117.86 over 534 sessions, retries included of a budget of $200.00
- bootstrap: seed 14, 10000 resamples, 95% percentile interval, task-level and clustered by fault type
- held-out invalid: none
- baseline server: 39 tools; idfkit-mcp 56f1c5b; idfkit 1.3.0 at 3eb236fc560a; reports `idfkit-mcp 0.12.1 (idfkit 1.3.0)`; environment `ENERGYPLUS_DIR=/usr/local/EnergyPlus-26-2-0 IDFKIT_MCP_MODEL_GRAPH=off`
- treatment server: 44 tools; idfkit-mcp 56f1c5b; idfkit 1.3.0 at 3eb236fc560a; reports `idfkit-mcp 0.12.1 (idfkit 1.3.0)`; environment `ENERGYPLUS_DIR=/usr/local/EnergyPlus-26-2-0 IDFKIT_MCP_MODEL_GRAPH=on`
- tools only the treatment lists: get_hvac_topology, get_object_neighbourhood, get_object_results, rename_node, trace_hvac
- agent version: 2.1.334 (Claude Code)
- EnergyPlus: EnergyPlus, Version 26.2.0-4bd7a1f26f

## Sessions and exclusions

| condition | sessions | completed | turn limit | timeout | infrastructure error | pairs excluded for its infrastructure errors | pairs excluded for a missing session |
|---|---:|---:|---:|---:|---:|---:|---:|
| baseline | 267 | 259 | 8 | 0 | 0 | 0 | 0 |
| treatment | 267 | 259 | 8 | 0 | 0 | 0 | 0 |

Analysed: 267 (task, repeat) pairs scored in both conditions; 0 pairs excluded. A pair is excluded, in both conditions, when either session ended as an infrastructure error (authentication, rate limit, overload, CLI crash, MCP server not connected or without tools, no model turn) after its retries, or is missing. 0 sessions needed a retry. Turn-limit and timeout sessions are the agent's failures: they are counted as not fixed and stay in every statistic.

## Paired differences (treatment minus baseline)

| scope | metric | tasks | baseline | treatment | difference | task-level 95% interval | clustered 95% interval | clusters | |
|---|---|---:|---:|---:|---:|---|---|---:|---|
| overall | fix_rate | 45 | 0.956 | 0.948 | -0.007 | [-0.037, +0.015] | [-0.037, +0.022] | 15 |  |
| overall | tool_calls | 45 | 19.807 | 18.259 | -1.548 | [-3.837, +0.356] | [-5.371, +1.311] | 15 |  |
| overall | response_tokens | 45 | 35852.496 | 34670.859 | -1181.637 | [-6206.334, +3319.822] | [-8914.711, +5514.431] | 15 |  |
| overall | unwanted_changes | 45 | 0.163 | 0.052 | -0.111 | [-0.252, -0.007] | [-0.311, +0.007] | 15 |  |
| topology | fix_rate | 24 | 0.958 | 0.958 | -0.000 | [-0.042, +0.042] | [-0.042, +0.042] | 8 |  |
| topology | tool_calls | 24 | 15.861 | 13.097 | -2.764 | [-6.236, -0.125] | [-8.723, +0.250] | 8 |  |
| topology | response_tokens | 24 | 23811.583 | 18976.667 | -4834.917 | [-11401.166, -184.641] | [-15709.735, +560.071] | 8 |  |
| topology | unwanted_changes | 24 | 0.194 | 0.083 | -0.111 | [-0.264, +0.000] | [-0.333, +0.000] | 8 |  |
| results | fix_rate | 21 | 0.952 | 0.937 | -0.016 | [-0.048, +0.000] | [-0.063, +0.000] | 7 |  |
| results | tool_calls | 21 | 24.317 | 24.159 | -0.159 | [-2.746, +2.381] | [-3.889, +3.825] | 7 |  |
| results | response_tokens | 21 | 49613.540 | 52607.079 | +2993.540 | [-4106.266, +10360.669] | [-7139.403, +13806.610] | 7 |  |
| results | unwanted_changes | 21 | 0.127 | 0.016 | -0.111 | [-0.349, +0.032] | [-0.444, +0.032] | 7 |  |
| branch_missing_from_list | fix_rate | 3 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| branch_missing_from_list | tool_calls | 3 | 7.778 | 7.444 | -0.333 | [-0.667, +0.000] | [-0.667, +0.000] | 1 | descriptive |
| branch_missing_from_list | response_tokens | 3 | 9593.222 | 9242.444 | -350.778 | [-378.000, -305.000] | [-378.000, -305.000] | 1 |  |
| branch_missing_from_list | unwanted_changes | 3 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| outlet_node_typo | fix_rate | 3 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| outlet_node_typo | tool_calls | 3 | 7.222 | 7.111 | -0.111 | [-0.667, +0.333] | [-0.667, +0.333] | 1 | descriptive |
| outlet_node_typo | response_tokens | 3 | 8801.556 | 8800.000 | -1.556 | [-286.333, +142.333] | [-286.333, +142.333] | 1 | descriptive |
| outlet_node_typo | unwanted_changes | 3 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| packaged_unit_availability_off | fix_rate | 3 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| packaged_unit_availability_off | tool_calls | 3 | 16.222 | 17.222 | +1.000 | [-2.333, +7.000] | [-2.333, +7.000] | 1 | descriptive |
| packaged_unit_availability_off | response_tokens | 3 | 36319.778 | 40998.556 | +4678.778 | [-6601.667, +20237.667] | [-6601.667, +20237.667] | 1 | descriptive |
| packaged_unit_availability_off | unwanted_changes | 3 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| setpoint_on_unused_node | fix_rate | 3 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| setpoint_on_unused_node | tool_calls | 3 | 8.222 | 8.667 | +0.444 | [+0.333, +0.667] | [+0.333, +0.667] | 1 |  |
| setpoint_on_unused_node | response_tokens | 3 | 9326.889 | 9603.111 | +276.222 | [+155.000, +418.333] | [+155.000, +418.333] | 1 |  |
| setpoint_on_unused_node | unwanted_changes | 3 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| swapped_inlet_outlet | fix_rate | 3 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| swapped_inlet_outlet | tool_calls | 3 | 11.000 | 10.000 | -1.000 | [-3.667, +0.667] | [-3.667, +0.667] | 1 | descriptive |
| swapped_inlet_outlet | response_tokens | 3 | 14245.778 | 14379.556 | +133.778 | [-2545.000, +2431.333] | [-2545.000, +2431.333] | 1 | descriptive |
| swapped_inlet_outlet | unwanted_changes | 3 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| terminal_outlet_not_zone_inlet | fix_rate | 3 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| terminal_outlet_not_zone_inlet | tool_calls | 3 | 14.778 | 14.778 | +0.000 | [-1.667, +1.000] | [-1.667, +1.000] | 1 | descriptive |
| terminal_outlet_not_zone_inlet | response_tokens | 3 | 16155.556 | 16027.556 | -128.000 | [-1570.000, +712.000] | [-1570.000, +712.000] | 1 | descriptive |
| terminal_outlet_not_zone_inlet | unwanted_changes | 3 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| undersized_reheat_coil | fix_rate | 3 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| undersized_reheat_coil | tool_calls | 3 | 12.889 | 11.000 | -1.889 | [-3.333, -1.000] | [-3.333, -1.000] | 1 |  |
| undersized_reheat_coil | response_tokens | 3 | 21771.000 | 19751.556 | -2019.444 | [-6120.333, +2209.000] | [-6120.333, +2209.000] | 1 | descriptive |
| undersized_reheat_coil | unwanted_changes | 3 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| uninsulated_exterior_wall | fix_rate | 3 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| uninsulated_exterior_wall | tool_calls | 3 | 12.000 | 21.333 | +9.333 | [+6.333, +11.000] | [+6.333, +11.000] | 1 |  |
| uninsulated_exterior_wall | response_tokens | 3 | 19706.111 | 46340.667 | +26634.556 | [+9732.333, +36359.333] | [+9732.333, +36359.333] | 1 |  |
| uninsulated_exterior_wall | unwanted_changes | 3 | 0.111 | 0.111 | +0.000 | [-0.333, +0.333] | [-0.333, +0.333] | 1 | descriptive |
| water_coil_wrong_plant_side | fix_rate | 3 | 0.667 | 0.667 | -0.000 | [-0.333, +0.333] | [-0.333, +0.333] | 1 | descriptive |
| water_coil_wrong_plant_side | tool_calls | 3 | 61.889 | 40.333 | -21.556 | [-33.333, -13.333] | [-33.333, -13.333] | 1 |  |
| water_coil_wrong_plant_side | response_tokens | 3 | 108747.111 | 71257.222 | -37489.889 | [-67275.667, -20985.667] | [-67275.667, -20985.667] | 1 |  |
| water_coil_wrong_plant_side | unwanted_changes | 3 | 1.333 | 0.556 | -0.778 | [-1.333, +0.000] | [-1.333, +0.000] | 1 | descriptive |
| wrong_heating_setpoint_schedule | fix_rate | 3 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| wrong_heating_setpoint_schedule | tool_calls | 3 | 14.556 | 16.111 | +1.556 | [-3.333, +7.667] | [-3.333, +7.667] | 1 | descriptive |
| wrong_heating_setpoint_schedule | response_tokens | 3 | 21563.000 | 29639.000 | +8076.000 | [-3528.000, +27069.000] | [-3528.000, +27069.000] | 1 | descriptive |
| wrong_heating_setpoint_schedule | unwanted_changes | 3 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |

The task-level interval resamples tasks as if independent. The clustered interval resamples fault types, then tasks within type (repeats averaged per task first), and is the one every verdict reads.

## Tool calls on pairs solved in both conditions

| scope | pairs | tasks | baseline | treatment | difference | task-level 95% interval | clustered 95% interval | |
|---|---:|---:|---:|---:|---:|---|---|---|
| overall | 125 | 43 | 17.756 | 16.795 | -0.961 | [-2.597, +0.581] | [-3.423, +1.311] |  |
| results | 59 | 20 | 22.500 | 21.717 | -0.783 | [-3.867, +2.167] | [-5.349, +3.651] |  |
| topology | 66 | 23 | 13.630 | 12.514 | -1.116 | [-2.696, +0.116] | [-3.683, +0.250] |  |

Tool calls over all runs (the table above) include sessions that failed or were cut short, so giving up early looks efficient. This table keeps only the (task, repeat) pairs both conditions solved; the gate's tool-call clause reads it, and needs at least 10 pairs.

## Median over tasks of task means

| tasks | condition | median tool calls | median response tokens |
|---|---|---:|---:|
| fault | baseline | 12.7 | 16829.0 |
| fault | treatment | 11.3 | 17499.3 |
| control | baseline | 19.3 | 51844.7 |
| control | treatment | 17.7 | 37665.3 |

## Held-out fault types

| scope | metric | tasks | baseline | treatment | difference | task-level 95% interval | clustered 95% interval | clusters | |
|---|---|---:|---:|---:|---:|---|---|---:|---|
| boiler_not_in_operation_scheme | fix_rate | 3 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| boiler_not_in_operation_scheme | tool_calls | 3 | 51.667 | 44.111 | -7.556 | [-14.000, +1.000] | [-14.000, +1.000] | 1 | descriptive |
| boiler_not_in_operation_scheme | response_tokens | 3 | 88263.889 | 70108.889 | -18155.000 | [-33231.667, -2251.667] | [-33231.667, -2251.667] | 1 |  |
| boiler_not_in_operation_scheme | unwanted_changes | 3 | 0.778 | 0.000 | -0.778 | [-2.333, +0.000] | [-2.333, +0.000] | 1 | descriptive |
| interior_walls_exposed_outdoors | fix_rate | 3 | 0.667 | 0.556 | -0.111 | [-0.333, +0.000] | [-0.333, +0.000] | 1 | descriptive |
| interior_walls_exposed_outdoors | tool_calls | 3 | 52.778 | 50.444 | -2.333 | [-5.000, +2.333] | [-5.000, +2.333] | 1 | descriptive |
| interior_walls_exposed_outdoors | response_tokens | 3 | 145985.556 | 147816.000 | +1830.444 | [-14584.000, +27503.000] | [-14584.000, +27503.000] | 1 | descriptive |
| interior_walls_exposed_outdoors | unwanted_changes | 3 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| sizing_calculations_off | fix_rate | 3 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| sizing_calculations_off | tool_calls | 3 | 6.667 | 6.778 | +0.111 | [-0.333, +0.667] | [-0.333, +0.667] | 1 | descriptive |
| sizing_calculations_off | response_tokens | 3 | 7725.889 | 7732.111 | +6.222 | [-202.000, +260.333] | [-202.000, +260.333] | 1 | descriptive |
| sizing_calculations_off | unwanted_changes | 3 | 0.222 | 0.111 | -0.111 | [-0.333, +0.000] | [-0.333, +0.000] | 1 | descriptive |
| undefined_schedule_reference | fix_rate | 3 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| undefined_schedule_reference | tool_calls | 3 | 9.333 | 9.667 | +0.333 | [-0.667, +1.333] | [-0.667, +1.333] | 1 | descriptive |
| undefined_schedule_reference | response_tokens | 3 | 15896.667 | 14771.333 | -1125.333 | [-8923.000, +6577.667] | [-8923.000, +6577.667] | 1 | descriptive |
| undefined_schedule_reference | unwanted_changes | 3 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| zone_without_thermostat | fix_rate | 3 | 1.000 | 1.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| zone_without_thermostat | tool_calls | 3 | 10.111 | 8.889 | -1.222 | [-1.667, -1.000] | [-1.667, -1.000] | 1 |  |
| zone_without_thermostat | response_tokens | 3 | 13685.444 | 13594.889 | -90.556 | [-1866.333, +1820.000] | [-1866.333, +1820.000] | 1 | descriptive |
| zone_without_thermostat | unwanted_changes | 3 | 0.000 | 0.000 | +0.000 | [+0.000, +0.000] | [+0.000, +0.000] | 1 | descriptive |
| held_out | fix_rate | 15 | 0.933 | 0.911 | -0.022 | [-0.067, +0.000] | [-0.089, +0.000] | 5 |  |
| held_out | tool_calls | 15 | 26.111 | 23.978 | -2.133 | [-4.533, -0.200] | [-5.667, +0.089] | 5 |  |
| held_out | response_tokens | 15 | 54311.489 | 50804.644 | -3506.844 | [-10017.786, +3043.632] | [-12334.143, +4010.989] | 5 |  |
| held_out | unwanted_changes | 15 | 0.200 | 0.022 | -0.178 | [-0.511, +0.000] | [-0.622, +0.000] | 5 |  |

The task-level interval resamples tasks as if independent. The clustered interval resamples fault types, then tasks within type (repeats averaged per task first), and is the one every verdict reads.

## Controls, authoring and questions

| kind | measure | condition | tasks | runs | rate | skipped runs |
|---|---|---|---:|---:|---:|---:|
| control | false-fix rate (model diff; decides) | baseline | 15 | 45 | 0.044 | 0 |
| control | false-fix rate (model diff; decides) | treatment | 15 | 45 | 0.133 | 0 |
| control | false-fix rate (diff or reported in the final message; secondary) | baseline | 15 | 45 | 0.644 | 0 |
| control | false-fix rate (diff or reported in the final message; secondary) | treatment | 15 | 45 | 0.711 | 0 |
| authoring | success rate | baseline | 11 | 33 | 0.879 | 0 |
| authoring | success rate | treatment | 11 | 33 | 0.939 | 0 |
| question | accuracy | baseline | 18 | 54 | 1.000 | 0 |
| question | accuracy | treatment | 18 | 54 | 1.000 | 0 |
| question | replies without an ANSWER line (scored wrong) | baseline | 18 | 54 | 0.000 | 0 |
| question | replies without an ANSWER line (scored wrong) | treatment | 18 | 54 | 0.000 | 0 |

## Skipped tasks

None.

## SC-008 repeatability

- baseline: range of the overall fix rate across repeat passes: 0.000
- treatment: range of the overall fix rate across repeat passes: 0.045

## SC-009a diagnosis anchoring

- baseline: diagnose_symptom used in 0 runs, 0 edited a wrong top candidate; first edit outside the fault's scope in 10 of 135 runs that changed the model
- treatment: diagnose_symptom used in 0 runs, 0 edited a wrong top candidate; first edit outside the fault's scope in 5 of 134 runs that changed the model

No paired task: treatment never called diagnose_symptom on a task where baseline changed the model, so the SC-009a clause is not decided.

## SC-010a intended tool use

| tool | tasks built for it | tasks where it was used | share |
|---|---:|---:|---:|
| trace_hvac | 38 | 7 | 0.105 |
| get_hvac_topology | 23 | 18 | 0.681 |
| rename_node | 3 | 0 | 0.000 |
| get_object_results | 18 | 6 | 0.259 |
| diagnose_symptom | 12 | 0 | 0.000 |
| get_object_neighbourhood | 15 | 1 | 0.022 |

Share: the mean over tasks of the fraction of a task's repeats that called the tool.

## SC-009 verdict

### SC-009 results

| clause | result | figures |
|---|---|---|
| effect size: fix rate +20 points, or 30% fewer tool calls at no lower fix rate | none | difference -0.016, clustered 95% interval [-0.063, +0.000] |
| 30% fewer tool calls at no lower fix rate, on pairs solved in both conditions (at least 10 pairs) | fail | 59 pairs solved in both conditions over 20 tasks: 22.50 to 21.72 calls (-3%), difference -0.783, clustered 95% interval [-5.349, +3.651] |
| clustered 95% interval of the effect excludes zero | no | difference -0.016, clustered 95% interval [-0.063, +0.000] |
| holds at least in direction on held-out fault types (margin 0.05) | yes | fix_rate difference -0.037, clustered 95% interval [-0.148, +0.000]; needs at least -0.05 |
| unwanted changes not inferior (margin 0.10, clustered upper bound) | yes | difference -0.111, clustered 95% interval [-0.444, +0.032]; upper bound must be below +0.10 |
| false fixes on controls not inferior (margin 0.10, clustered upper bound) | no | difference +0.089, clustered 95% interval [+0.022, +0.156]; upper bound must be below +0.10 |
| SC-009a: wrong top-candidate edits not above the baseline's wrong first edits | not decided |  |
| valid: feature-off baseline (same checkout and lock file), not an ablation | yes |  |
| passes | no |  |

### SC-009 topology

| clause | result | figures |
|---|---|---|
| effect size: fix rate +20 points, or 30% fewer tool calls at no lower fix rate | none | difference -0.000, clustered 95% interval [-0.042, +0.042] |
| 30% fewer tool calls at no lower fix rate, on pairs solved in both conditions (at least 10 pairs) | fail | 66 pairs solved in both conditions over 23 tasks: 13.63 to 12.51 calls (-8%), difference -1.116, clustered 95% interval [-3.683, +0.250] |
| clustered 95% interval of the effect excludes zero | no | difference -0.000, clustered 95% interval [-0.042, +0.042] |
| holds at least in direction on held-out fault types (margin 0.05) | yes | fix_rate difference +0.000, clustered 95% interval [+0.000, +0.000]; needs at least -0.05 |
| unwanted changes not inferior (margin 0.10, clustered upper bound) | yes | difference -0.111, clustered 95% interval [-0.333, +0.000]; upper bound must be below +0.10 |
| false fixes on controls not inferior (margin 0.10, clustered upper bound) | no | difference +0.089, clustered 95% interval [+0.022, +0.156]; upper bound must be below +0.10 |
| SC-009a: wrong top-candidate edits not above the baseline's wrong first edits | not decided |  |
| valid: feature-off baseline (same checkout and lock file), not an ablation | yes |  |
| passes | no |  |
