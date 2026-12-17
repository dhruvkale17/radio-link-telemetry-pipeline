"""Environment-based configuration with sensible local defaults."""

from dataclasses import dataclass
import os


@dataclass(frozen=True)
class Settings:
    # Simulator
    device_id: str
    sample_rate_hz: float
    udp_target_host: str
    udp_port: int
    sim_control_port: int

    # Gateway
    udp_bind_host: str
    gateway_control_port: int
    sim_control_host: str
    gateway_status_interval_sec: float

    # MQTT (used from Step 2 onwards)
    mqtt_host: str
    mqtt_port: int
    mqtt_topic_prefix: str

    # InfluxDB v2 (used from Step 3 onwards)
    influxdb_url: str
    influxdb_org: str
    influxdb_bucket: str
    influxdb_token: str


def load_settings() -> Settings:
    return Settings(
        device_id=os.getenv("DEVICE_ID", "ue-01"),
        sample_rate_hz=float(os.getenv("SAMPLE_RATE_HZ", "5.0")),
        udp_target_host=os.getenv("UDP_TARGET_HOST", "127.0.0.1"),
        udp_port=int(os.getenv("UDP_PORT", "5005")),
        sim_control_port=int(os.getenv("SIM_CONTROL_PORT", "9001")),
        udp_bind_host=os.getenv("UDP_BIND_HOST", "0.0.0.0"),
        gateway_control_port=int(os.getenv("GATEWAY_CONTROL_PORT", "9000")),
        sim_control_host=os.getenv("SIM_CONTROL_HOST", "127.0.0.1"),
        gateway_status_interval_sec=float(
            os.getenv("GATEWAY_STATUS_INTERVAL_SEC", "5.0")
        ),
        mqtt_host=os.getenv("MQTT_HOST", "127.0.0.1"),
        mqtt_port=int(os.getenv("MQTT_PORT", "1883")),
        mqtt_topic_prefix=os.getenv("MQTT_TOPIC_PREFIX", "demo").strip("/"),
        influxdb_url=os.getenv("INFLUXDB_URL", "http://127.0.0.1:8086"),
        influxdb_org=os.getenv("INFLUXDB_ORG", "radio-lab"),
        influxdb_bucket=os.getenv("INFLUXDB_BUCKET", "telemetry"),
        influxdb_token=os.getenv(
            "INFLUXDB_TOKEN", "radio-demo-super-secret-token"
        ),
    )
