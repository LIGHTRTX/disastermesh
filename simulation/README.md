# Simulation (all results here are SIMULATED)

The simulator drives the **production** protocol code (`shared/python/dmesh_core`: the same
sender, reassembler, gateway engine, store and receiver that the Pi and laptop run) over
simulated BLE links. Only the radio is simulated.

```bash
python simulation/run_scenarios.py            # S01-S20 -> research/results/simulation_scenarios.json
python simulation/run_scenarios.py S07 S12    # selected scenarios
python simulation/packet_loss/sweep.py        # delivery/latency vs loss and link rate
```

`network/netsim.py` — discrete-time links with configurable MTU, byte rate, latency, jitter,
loss (iid), duplication, reordering, corruption and connect/disconnect schedules.
`scenarios/scenarios.py` — S01 basic delivery, S02 MTU 64/185/247/512, S03 loss, S04 reorder,
S05 duplicates, S06 laptop outage buffering, S07 reconnect priority order, S08 bit-plane exact,
S09 refinement association, S10 temporal reference loss + keyframe, S11 throughput collapse,
S12 store overflow, S13 gateway restart persistence, S14 telemetry, S15 corrupted packets,
S16 camera reboot/session, S17 version mismatch, S18 malformed packets, S19 incomplete objects,
S20 combined stress.
`hardware_mocks/` — mock Arduino serial source producing DMT/1 lines.

Simulated link rates are parameters, **not** BLE measurements.
