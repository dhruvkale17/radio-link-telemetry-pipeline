"""Shared MQTT client helper with automatic reconnect and graceful shutdown."""

import logging
import threading
import uuid
from typing import Callable

import paho.mqtt.client as mqtt

logger = logging.getLogger(__name__)


def create_mqtt_client(
    client_id_prefix: str,
    host: str,
    port: int,
    stop_event: threading.Event,
    on_connect_extra: Callable[[mqtt.Client], None] | None = None,
    on_message: Callable[[mqtt.Client, object, mqtt.MQTTMessage], None] | None = None,
) -> mqtt.Client:
    """Creates, connects, and starts a paho-mqtt v2 client with auto-reconnect."""
    unique_id = f"{client_id_prefix}-{uuid.uuid4().hex[:8]}"
    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=unique_id,
    )
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    def handle_connect(
        c: mqtt.Client,
        _userdata: object,
        _flags: mqtt.ConnectFlags,
        reason_code: mqtt.ReasonCode,
        _properties: mqtt.Properties | None,
    ) -> None:
        if reason_code.is_failure:
            logger.warning("MQTT connection failed (%s); will retry", reason_code)
            return
        logger.info("Connected to MQTT broker at %s:%d as %s", host, port, unique_id)
        if on_connect_extra is not None:
            on_connect_extra(c)

    def handle_disconnect(
        _c: mqtt.Client,
        _userdata: object,
        _flags: mqtt.DisconnectFlags,
        reason_code: mqtt.ReasonCode,
        _properties: mqtt.Properties | None,
    ) -> None:
        if not stop_event.is_set():
            logger.warning("Disconnected from MQTT broker (%s); reconnecting...", reason_code)

    client.on_connect = handle_connect
    client.on_disconnect = handle_disconnect
    if on_message is not None:
        client.on_message = on_message

    while not stop_event.is_set():
        try:
            client.connect(host, port, keepalive=30)
            client.loop_start()
            return client
        except OSError as exc:
            logger.warning("MQTT broker %s:%d unreachable (%s); retrying in 2s...", host, port, exc)
            stop_event.wait(2.0)

    return client
