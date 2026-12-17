"""MQTT-to-InfluxDB v2 ingestor for radio-link telemetry and gateway health."""

import logging
import signal
import threading
from datetime import datetime, timezone

from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.write_api import WriteOptions
import paho.mqtt.client as mqtt
from pydantic import ValidationError

from src.config import load_settings
from src.models import GatewayStatus, TelemetrySample
from src.mqtt_utils import create_mqtt_client

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] ingestor: %(message)s",
)
logger = logging.getLogger(__name__)


def extract_topic_device_id(topic: str) -> str | None:
    """Extracts `<device_id>` from `<prefix>/<device_id>/metrics`."""
    parts = topic.split("/")
    if len(parts) < 3 or parts[-1] != "metrics":
        return None
    return parts[-2]


def sample_to_point(sample: TelemetrySample) -> Point:
    """Converts a validated TelemetrySample into an InfluxDB Point."""
    ts = datetime.fromtimestamp(sample.timestamp, tz=timezone.utc)
    return (
        Point("radio_metrics")
        .tag("device_id", sample.device_id)
        .field("seq", sample.seq)
        .field("rsrp_dbm", sample.rsrp_dbm)
        .field("sinr_db", sample.sinr_db)
        .field("throughput_mbps", sample.throughput_mbps)
        .field("latency_ms", sample.latency_ms)
        .field("packet_loss_pct", sample.packet_loss_pct)
        .time(ts, WritePrecision.MS)
    )


def status_to_point(status: GatewayStatus) -> Point:
    """Converts a GatewayStatus message into an InfluxDB Point."""
    ts = datetime.fromtimestamp(status.timestamp, tz=timezone.utc)
    return (
        Point("gateway_status")
        .field("packets_received", status.packets_received)
        .field("packets_dropped", status.packets_dropped)
        .time(ts, WritePrecision.MS)
    )


def main() -> None:
    settings = load_settings()
    stop_event = threading.Event()

    def handle_signal(signum: int, _frame: object) -> None:
        logger.info("Received signal %d, shutting down...", signum)
        stop_event.set()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    influx_client = InfluxDBClient(
        url=settings.influxdb_url,
        token=settings.influxdb_token,
        org=settings.influxdb_org,
    )
    write_api = influx_client.write_api(
        write_options=WriteOptions(batch_size=10, flush_interval=500, jitter_interval=0)
    )

    metrics_topic = f"{settings.mqtt_topic_prefix}/+/metrics"
    status_topic = f"{settings.mqtt_topic_prefix}/gateway/status"

    def on_connect_subscribe(client: mqtt.Client) -> None:
        client.subscribe([(metrics_topic, 0), (status_topic, 1)])
        logger.info("Subscribed to %s and %s", metrics_topic, status_topic)

    def on_message(
        _client: mqtt.Client, _userdata: object, msg: mqtt.MQTTMessage
    ) -> None:
        try:
            topic_device = extract_topic_device_id(msg.topic)
            if topic_device is not None:
                sample = TelemetrySample.model_validate_json(msg.payload)
                if sample.device_id != topic_device:
                    logger.warning(
                        "Topic/payload device_id mismatch (%s vs %s); dropping message",
                        topic_device,
                        sample.device_id,
                    )
                    return
                write_api.write(bucket=settings.influxdb_bucket, record=sample_to_point(sample))
            elif msg.topic == status_topic:
                status = GatewayStatus.model_validate_json(msg.payload)
                write_api.write(bucket=settings.influxdb_bucket, record=status_to_point(status))
        except (ValidationError, UnicodeDecodeError, ValueError) as exc:
            logger.warning("Ignoring invalid MQTT payload on %s: %s", msg.topic, exc)
        except Exception as exc:  # noqa: BLE001
            logger.error("Failed writing to InfluxDB: %s", exc)

    mqtt_client = create_mqtt_client(
        client_id_prefix="radio-ingestor",
        host=settings.mqtt_host,
        port=settings.mqtt_port,
        stop_event=stop_event,
        on_connect_extra=on_connect_subscribe,
        on_message=on_message,
    )

    logger.info(
        "Ingestor running (InfluxDB=%s, org=%s, bucket=%s)",
        settings.influxdb_url,
        settings.influxdb_org,
        settings.influxdb_bucket,
    )
    stop_event.wait()

    mqtt_client.loop_stop()
    mqtt_client.disconnect()
    write_api.close()
    influx_client.close()
    logger.info("Ingestor stopped.")


if __name__ == "__main__":
    main()
