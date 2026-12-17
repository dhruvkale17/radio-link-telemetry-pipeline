"""Unit tests for MQTT topic parsing and InfluxDB point serialization."""

from src.ingestor import extract_topic_device_id, sample_to_point, status_to_point
from src.models import GatewayStatus, TelemetrySample


def test_extract_topic_device_id() -> None:
    assert extract_topic_device_id("demo/ue-01/metrics") == "ue-01"
    assert extract_topic_device_id("lab/6g/ue-02/metrics") == "ue-02"
    assert extract_topic_device_id("demo/gateway/status") is None
    assert extract_topic_device_id("metrics") is None


def test_sample_to_point_line_protocol() -> None:
    sample = TelemetrySample(
        device_id="ue-01",
        timestamp=1734340000.5,
        seq=7,
        rsrp_dbm=-79.0,
        sinr_db=18.5,
        throughput_mbps=215.0,
        latency_ms=5.2,
        packet_loss_pct=0.05,
    )
    line = sample_to_point(sample).to_line_protocol()
    assert line.startswith("radio_metrics,device_id=ue-01 ")
    assert "sinr_db=18.5" in line
    assert "rsrp_dbm=-79" in line
    assert "throughput_mbps=215" in line


def test_status_to_point_line_protocol() -> None:
    status = GatewayStatus(
        timestamp=1734340005.0,
        packets_received=250,
        packets_dropped=3,
    )
    line = status_to_point(status).to_line_protocol()
    assert line.startswith("gateway_status ")
    assert "packets_received=250i" in line
    assert "packets_dropped=3i" in line
