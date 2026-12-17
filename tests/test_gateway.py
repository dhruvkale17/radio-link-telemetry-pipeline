"""Unit tests for gateway packet parsing, drop counting, and TCP control validation."""

import json

from src.gateway import PacketValidator, validate_control_command


def _sample_bytes(**overrides: object) -> bytes:
    payload = {
        "device_id": "ue-01",
        "timestamp": 1734340000.5,
        "seq": 1,
        "rsrp_dbm": -80.0,
        "sinr_db": 16.0,
        "throughput_mbps": 190.0,
        "latency_ms": 5.5,
        "packet_loss_pct": 0.1,
    }
    payload.update(overrides)
    return json.dumps(payload).encode("utf-8")


def test_validator_accepts_valid_and_counts_dropped() -> None:
    validator = PacketValidator()

    accepted = validator.process_datagram(_sample_bytes(seq=1))
    assert accepted is not None
    assert accepted.seq == 1

    # Malformed JSON
    assert validator.process_datagram(b"{not-valid-json") is None
    # Non-UTF8 bytes
    assert validator.process_datagram(b"\xff\xfe\xfd") is None
    # Out-of-range RSRP
    assert validator.process_datagram(_sample_bytes(rsrp_dbm=5.0)) is None
    # Uninitialized 1970 timestamp
    assert validator.process_datagram(_sample_bytes(timestamp=10.0)) is None

    status = validator.snapshot_status(now=1734340005.0)
    assert status.packets_received == 1
    assert status.packets_dropped == 4


def test_control_command_validation() -> None:
    assert validate_control_command("set_rate 10") is None
    assert validate_control_command("inject_degradation") is None
    assert validate_control_command("inject_degradation 5.5") is None

    # Syntax, non-finite, and range rejections
    assert validate_control_command("") is not None
    assert validate_control_command("drop_all") is not None
    assert validate_control_command("set_rate fast") is not None
    assert validate_control_command("set_rate nan") is not None
    assert validate_control_command("set_rate inf") is not None
    assert validate_control_command("set_rate 0.1") is not None
    assert validate_control_command("set_rate 100") is not None
    assert validate_control_command("set_rate") is not None
    assert validate_control_command("inject_degradation abc") is not None
    assert validate_control_command("inject_degradation nan") is not None
    assert validate_control_command("inject_degradation 120") is not None
