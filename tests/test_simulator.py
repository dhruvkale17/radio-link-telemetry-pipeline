"""Unit tests for the radio-link channel simulator and TCP control commands."""

import random

from src.simulator import RadioChannelSimulator


def test_simulator_generates_valid_correlated_samples() -> None:
    random.seed(42)
    sim = RadioChannelSimulator(device_id="ue-01", sample_rate_hz=5.0)

    normal = sim.next_sample(now=1734340000.0)
    assert normal.device_id == "ue-01"
    assert normal.seq == 0
    assert normal.sinr_db > 10.0
    assert normal.throughput_mbps > 100.0

    # Inject degradation and verify signal quality drops and latency/loss rise
    sim.inject_degradation(duration_sec=5.0, now=1734340000.0)
    degraded = sim.next_sample(now=1734340001.0)
    assert degraded.seq == 1
    assert degraded.rsrp_dbm < normal.rsrp_dbm
    assert degraded.sinr_db < normal.sinr_db
    assert degraded.throughput_mbps < normal.throughput_mbps
    assert degraded.latency_ms > normal.latency_ms


def test_simulator_control_commands() -> None:
    sim = RadioChannelSimulator(device_id="ue-01", sample_rate_hz=5.0)

    assert sim.execute_command("set_rate 10") == "OK rate=10.0"
    assert sim.sample_rate_hz == 10.0

    assert sim.execute_command("inject_degradation 4") == "OK degradation=4.0s"
    assert sim.execute_command("set_rate nan").startswith("ERR")
    assert sim.execute_command("set_rate 99").startswith("ERR")
    assert sim.execute_command("unknown_cmd").startswith("ERR")
