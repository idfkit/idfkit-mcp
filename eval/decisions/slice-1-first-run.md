# First full evaluation: findings for the maintainer's review (FR-046)

**Run**: [`eval/runs/2026-12-02-full-1`](../runs/2026-12-02-full-1/summary.md), 2026-12-02.
**Decision**: not taken here. FR-046 asks a maintainer to review a run that shows no benefit before the next
story is started, and T129 reserves the gate decision for a maintainer. This note records what the run shows and
what it cannot show.

## What was run

- 89 tasks (45 fault tasks over 15 fault types, 15 controls, 11 authoring tasks, 18 questions), 3 repeats, two
  conditions: 534 sessions, all scored, none excluded. 8 sessions per condition reached the turn limit.
- Both conditions ran idfkit-mcp `56f1c5b` on idfkit 1.3.0 at `3eb236f`, with EnergyPlus 26.2.0 and
  `claude-sonnet-5-5` through Claude Code 2.1.334. The baseline is the same server with
  `IDFKIT_MCP_MODEL_GRAPH=off`: 39 tools against 44.
- Cost: $117.86 at list price, split evenly ($59.55 baseline, $58.31 treatment). Wall clock: 1 h 48 min at 4 units
  in flight.

## What it shows

| Measure | Baseline | Treatment | Difference | Clustered 95% interval |
|---|---:|---:|---:|---|
| Fix rate, all fault tasks | 0.956 | 0.948 | -0.007 | [-0.037, +0.022] |
| Fix rate, topology faults | 0.958 | 0.958 | 0.000 | [-0.042, +0.042] |
| Fix rate, results faults | 0.952 | 0.937 | -0.016 | [-0.063, 0.000] |
| Fix rate, held-out faults | 0.933 | 0.911 | -0.022 | [-0.089, 0.000] |
| Tool calls, pairs both solved | 17.8 | 16.8 | -1.0 | [-3.4, +1.3] |
| Unwanted changes per fault task | 0.163 | 0.052 | -0.111 | [-0.311, +0.007] |
| False fixes on controls (model diff) | 0.044 | 0.133 | +0.089 | [+0.022, +0.156] |
| Authoring success | 0.879 | 0.939 | | 33 runs each |
| Question accuracy | 1.000 | 1.000 | | 54 runs each |

**SC-009 does not pass**, for the topology layer or the results layer. No fix-rate gain, and tool calls on pairs
both conditions solved fell by 3% to 8%, against the 30% the gate asks for.

Three observations stand out:

1. **The baseline is at the ceiling.** It fixes 96% of the faults. The designed connection faults make EnergyPlus
   stop with a fatal error that names the nodes, and a design-day run of these models takes under half a second.
   The baseline agent runs the simulation, reads the error and fixes the model in about seven tool calls. The
   feature's premise, that a connection fault is invisible until minutes of simulation have been spent, does not
   hold on models of this size.
2. **Agents rarely choose the new tools.** `get_hvac_topology` was used on 68% of the tasks built for it,
   `get_object_results` on 26%, `trace_hvac` on 11%, `get_object_neighbourhood` on 2% and `rename_node` on none
   (SC-010a asks for 80%). The connection findings reach the agent through `check_model_integrity`, which both
   conditions have.
3. **Two smaller signals point in opposite directions.** With the feature, agents changed fewer correct parts of
   a faulty model (0.05 against 0.16 changes per task), and edited a fault-free model more often (6 of 45 control
   runs against 2). Both rest on few events.

## What it cannot show

- **Whether the feature helps on harder tasks.** With a 96% baseline there is no room for a fix-rate gain. The
  catalogue measures faults a capable agent already repairs from EnergyPlus's own messages.
- **Whether it helps where simulation is slow or unavailable.** Every model here simulates in under a second for
  design days. A model that takes minutes, an annual run, or a client without EnergyPlus was not tested.
- **Whether it helps a weaker or cheaper agent.** One model was tested.
- **Diagnosis.** `diagnose_symptom` does not exist, so SC-009a is undecided.
- **A connection benefit on held-out faults.** The two held-out topology faults are not connection faults.

## What I would change before another run

1. Drop or down-weight the faults the baseline fixes in every repeat, chosen before the run from this one, and
   say so; add faults that do not stop EnergyPlus (a wrong but connected node, a swapped setpoint node, a coil on
   the wrong loop) and faults on large models.
2. Add a condition with simulation disabled or made costly, which is where a static check should earn its place.
3. Add a second, cheaper agent model.
4. Have held-out connection faults written by someone who did not write the checks.

## Reading for the feature

The connection checks remain worth having as a fast lint for people and for clients without EnergyPlus. This run
gives no evidence that the agent-facing tools of the topology and results layers improve an agent's outcome, and
so no basis yet to merge the experimental layers (idfkit #370) or to start User Story 6.
