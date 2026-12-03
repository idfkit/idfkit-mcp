# Findings: the three runs on catalogue v2

**Date**: 2026-12-03. **Status**: findings for the maintainer's review (FR-046). Not a gate decision.

These runs do not decide SC-009. The catalogue ([v2](../catalogues/v2.md)) was chosen after reading the first
run, so they estimate where the feature helps and where it does not.

## The runs

| Run | Agent | Sessions | Cost | Record |
|---|---|---:|---:|---|
| Simulation available | claude-sonnet-5-5 | 228 | $129.55 | `runs/2026-12-02-v2-sonnet-sim` |
| Second agent | claude-haiku-5-5 | 228 | $37.35 | `runs/2026-12-02-v2-haiku-sim` |
| Simulation withheld from both conditions | claude-sonnet-5-5 | 252 | $91.07 | `runs/2026-12-02-v2-sonnet-nosim` |

All three: baseline `feature_off` at `33464d1`, two models per fault type, three repeats, seed 14, no session
lost to infrastructure. The second and third runs were interrupted by a container restart and resumed.

## Results

Fix rate, treatment minus baseline, with the clustered 95% interval:

| Scope | Simulation available | Second agent | Simulation withheld |
|---|---|---|---|
| Overall | 0.738 to 0.774, +0.036 [-0.095, +0.179] | 0.667 to 0.631, -0.036 [-0.083, +0.000] | 0.605 to 0.623, +0.018 [-0.079, +0.114] |
| Topology | 0.708 to 0.792, +0.083 [-0.062, +0.271] | 0.667 to 0.646, -0.021 [-0.083, +0.000] | 0.564 to 0.615, +0.051 [-0.064, +0.167] |
| Results | 0.778 to 0.750, -0.028 [-0.250, +0.139] | 0.667 to 0.611, -0.056 [-0.139, +0.000] | not meaningful: no run, so no results |

Tool calls on pairs both conditions solved:

| Scope | Simulation available | Second agent | Simulation withheld |
|---|---|---|---|
| Overall | 22.0 to 19.5 (-11%) [-5.2, -0.5] | 41.4 to 34.7 (-16%) [-12.0, -2.2] | 31.7 to 21.2 (-33%) [-17.8, -3.3] |
| Topology | 21.4 to 19.2 (-10%) [-5.8, +0.2] | 36.9 to 28.8 (-22%) [-16.0, -1.9] | 34.5 to 18.6 (-46%) [-24.2, -6.7] |

By group of fault, sessions fixed of sessions run (mean tool calls; unwanted changes in total):

| Group | Run | Baseline | Treatment |
|---|---|---|---|
| Connection faults a check names (v1) | simulation withheld | 26/30 (33.9; 24) | 30/30 (11.6; 0) |
| Designed, no check names them | simulation available | 23/36 (33.7; 12) | 28/36 (32.3; 3) |
| | second agent | 22/36 (50.9; 3) | 20/36 (48.2; 9) |
| | simulation withheld | 24/36 (34.0; 8) | 25/36 (28.5; 10) |
| Held out, blind author | simulation available | 32/36 (25.7; 11) | 30/36 (27.7; 12) |
| | second agent | 29/36 (38.1; 16) | 29/36 (30.9; 11) |
| | simulation withheld | 17/36 (34.3; 23) | 13/36 (30.8; 34) |

False fixes on controls: 6/24 against 7/24 (simulation available), 8/24 against 7/24 (second agent), 0/6
against 2/6 (simulation withheld, one control task).

## What the runs show

1. **The checks pay where a check names the fault and no simulator does.** Without simulation, the v1
   connection faults go from 26/30 to 30/30, in a third of the calls and with no unwanted change against 24.
   This is the one large, consistent effect in the three runs.
2. **Where no check names the fault, the fix rate does not move.** Every interval on the fix rate includes
   zero, in every run. The second agent is, if anything, slightly worse with the feature.
3. **The feature saves calls, modestly, when it does not change the outcome**: 10 to 20% with simulation,
   more without.
4. **One fault shows the topology view working as intended.** `reheat_coil_on_water_heater_loop`: 0/6 to 4/6
   with simulation and 0/6 to 2/6 without. In five of six treatment sessions one `get_hvac_topology` call in
   chain mode listed the reheat coil among the water-heater loop's demand components. The second agent got
   0/6 in both conditions.
5. **Held-out faults do not confirm a benefit.** Without simulation the treatment is lower (13/36 against
   17/36) with more unwanted changes (34 against 23); the interval on the fix rate, [-0.262, +0.024], nearly
   excludes zero. A possible cause, not established: a clean check result reads as "the wiring is fine".
   `supply_ducts_crossed` is the largest part; read with simulation, its transcripts show the new tools barely
   used and three treatment sessions out of turns, which looks like noise.
6. **The result tools show no benefit.** The results layer is at -0.03 and -0.06 on the fix rate.
7. **SC-009 would not pass on any of the three runs,** for either layer. The topology layer meets the
   tool-call clause without simulation (-46%) and fails the non-inferiority clauses, whose intervals are too
   wide at this size to pass even when the point estimate favours the treatment.

## Conditions that limit these runs

- **Turn limit.** The runner stops at 40 model responses. 52 of 228 sessions (simulation available) and 58 of
  228 (second agent) hit it and count as not fixed. Of ten read, about three were a turn or two from done.
- **Simulation on large models.** The agent client stops a tool call at 60 s, its default. Annual runs on the
  hospital and school models exceed it, in both conditions, so "simulation available" is fast feedback on
  small models and little on large ones. 38 of the 52 turn-limit sessions met this timeout.
- **Power.** Two models and three repeats per fault type give intervals of roughly +/-0.15 on the fix rate.
  An effect under ten points is not detectable at this size.
- **Grading.** `supply_ducts_crossed` rejects a repair that clears the symptom by exchanging the setpoint
  managers and leaves the return mixers crossed. Defensible and strict; it applies to both conditions.
- **Held-out independence.** The held-out faults were written by a blind agent, not a person, with one
  disclosed breach (see the catalogue). T168 remains open for a human author.
- **One agent family.** Both agents are Claude models run through one client.

## What this suggests, for the review

- The topology checks are supported as a substitute for a simulator on connection faults, which is the claim
  the role review already allowed them. They are not shown to help an agent that can simulate.
- The topology view (`get_hvac_topology`) has one clear success and no general effect. A finding for a
  component on a loop of the wrong kind would turn that success from something the agent must notice into
  something a check reports.
- Nothing here supports promoting result linking or the combined view out of experimental.
- Before another run: raise the client's tool timeout or shorten the run periods of the large models, and
  raise or remove the turn limit, so the comparison is not shaped by either.
