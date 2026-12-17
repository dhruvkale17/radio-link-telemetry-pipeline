"""Schemas and physical range validation for radio-link telemetry."""

from pydantic import BaseModel, ConfigDict, Field

MIN_VALID_TIMESTAMP = 1_577_836_800.0  # 2020-01-01T00:00:00Z (rejects uninitialized 1970 RTC clocks)
MAX_VALID_TIMESTAMP = 4_102_444_800.0  # 2100-01-01T00:00:00Z


class TelemetrySample(BaseModel):
    """Single radio-link measurement datagram."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    device_id: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    timestamp: float = Field(
        ge=MIN_VALID_TIMESTAMP,
        le=MAX_VALID_TIMESTAMP,
        description="Unix timestamp in seconds",
    )
    seq: int = Field(ge=0, description="Monotonic packet sequence number")
    rsrp_dbm: float = Field(ge=-140.0, le=-40.0, description="Reference Signal Received Power (dBm)")
    sinr_db: float = Field(ge=-20.0, le=50.0, description="Signal-to-Interference-plus-Noise Ratio (dB)")
    throughput_mbps: float = Field(ge=0.0, le=10000.0, description="Downlink throughput (Mbit/s)")
    latency_ms: float = Field(ge=0.0, le=5000.0, description="Round-trip latency (ms)")
    packet_loss_pct: float = Field(ge=0.0, le=100.0, description="Packet loss percentage (%)")


class GatewayStatus(BaseModel):
    """Periodic health summary emitted by the UDP-to-MQTT gateway."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    timestamp: float = Field(ge=MIN_VALID_TIMESTAMP, le=MAX_VALID_TIMESTAMP)
    packets_received: int = Field(ge=0, description="Valid telemetry packets accepted")
    packets_dropped: int = Field(ge=0, description="Malformed or out-of-range datagrams dropped")
