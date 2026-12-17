"""Unit tests for radio telemetry schema and physical range validation."""

import pytest
from pydantic import ValidationError

from src.models import GatewayStatus, TelemetrySample


def _valid_sample_payload() -> dict:
    return {
        "device_id": "ue-01",
        "timestamp": 1734340000.123,
        "seq": 42,
        "rsrp_dbm": -78.5,
        "sinr_db": 18.2,
        "throughput_mbps": 210.4,
        "latency_ms": 5.3,
        "packet_loss_pct": 0.05,
    }


def test_valid_telemetry_sample() -> None:
    sample = TelemetrySample(**_valid_sample_payload())
    assert sample.device_id == "ue-01"
    assert sample.sinr_db == pytest.approx(18.2)


@pytest.mark.parametrize(
    "field,bad_value",
    [
        ("timestamp", 1.0),                 # uninitialized 1970 RTC clock
        ("timestamp", float("nan")),        # non-finite float
        ("rsrp_dbm", -150.0),               # below -140 dBm
        ("rsrp_dbm", -10.0),                # above -40 dBm
        ("sinr_db", -25.0),                 # below -20 dB
        ("sinr_db", 60.0),                  # above 50 dB
        ("sinr_db", float("inf")),          # non-finite float
        ("throughput_mbps", -1.0),          # negative throughput
        ("latency_ms", -0.5),               # negative latency
        ("packet_loss_pct", 101.0),         # above 100%
        ("seq", -1),                        # negative sequence number
        ("device_id", ""),                  # empty device_id
    ],
)
def test_out_of_range_telemetry_rejected(field: str, bad_value: object) -> None:
    payload = _valid_sample_payload()
    payload[field] = bad_value
    with pytest.raises(ValidationError):
        TelemetrySample(**payload)


def test_extra_fields_forbidden() -> None:
    payload = _valid_sample_payload()
    payload["unexpected_key"] = 123
    with pytest.raises(ValidationError):
        TelemetrySample(**payload)


def test_gateway_status_validation() -> None:
    status = GatewayStatus(timestamp=1734340000.0, packets_received=100, packets_dropped=2)
    assert status.packets_received == 100
    assert status.packets_dropped == 2
