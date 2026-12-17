"""Gateway: validates UDP telemetry, tracks packet health, and relays TCP control."""

import logging
import math
import signal
import socket
import threading
import time
from pydantic import ValidationError

from src.config import load_settings
from src.models import GatewayStatus, TelemetrySample
from src.mqtt_utils import create_mqtt_client

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] gateway: %(message)s",
)
logger = logging.getLogger(__name__)

ALLOWED_COMMANDS = {"set_rate", "inject_degradation"}
MIN_RATE_HZ = 1.0
MAX_RATE_HZ = 50.0
MIN_DEGRADATION_SEC = 0.5
MAX_DEGRADATION_SEC = 60.0
MAX_CONTROL_LINE_BYTES = 1024


class PacketValidator:
    """Validates raw UDP JSON datagrams and counts accepted vs dropped packets."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._packets_received = 0
        self._packets_dropped = 0

    def process_datagram(self, raw_bytes: bytes) -> TelemetrySample | None:
        try:
            sample = TelemetrySample.model_validate_json(raw_bytes)
        except (ValidationError, UnicodeDecodeError, ValueError) as exc:
            with self._lock:
                self._packets_dropped += 1
                dropped = self._packets_dropped
            first_error = exc.errors()[0]["msg"] if isinstance(exc, ValidationError) else str(exc)
            logger.warning("Dropped malformed packet (#%d): %s", dropped, first_error)
            return None

        with self._lock:
            self._packets_received += 1
        return sample

    def snapshot_status(self, now: float | None = None) -> GatewayStatus:
        ts = time.time() if now is None else now
        with self._lock:
            return GatewayStatus(
                timestamp=round(ts, 3),
                packets_received=self._packets_received,
                packets_dropped=self._packets_dropped,
            )


def validate_control_command(raw_line: str) -> str | None:
    """Returns an error string if the control command syntax or bounds are invalid, else None."""
    parts = raw_line.strip().split()
    if not parts:
        return "ERR empty command"
    cmd = parts[0].lower()
    if cmd not in ALLOWED_COMMANDS:
        return f"ERR unsupported command '{cmd}' (allowed: set_rate, inject_degradation)"
    if cmd == "set_rate":
        if len(parts) != 2:
            return "ERR usage: set_rate <hz>"
        try:
            rate = float(parts[1])
        except ValueError:
            return "ERR rate must be a finite number"
        if not math.isfinite(rate) or not (MIN_RATE_HZ <= rate <= MAX_RATE_HZ):
            return f"ERR rate must be between {MIN_RATE_HZ} and {MAX_RATE_HZ} Hz"
    elif cmd == "inject_degradation" and len(parts) == 2:
        try:
            duration = float(parts[1])
        except ValueError:
            return "ERR duration must be a finite number"
        if not math.isfinite(duration) or not (
            MIN_DEGRADATION_SEC <= duration <= MAX_DEGRADATION_SEC
        ):
            return (
                f"ERR duration must be between {MIN_DEGRADATION_SEC} "
                f"and {MAX_DEGRADATION_SEC} seconds"
            )
    elif cmd == "inject_degradation" and len(parts) > 2:
        return "ERR usage: inject_degradation [seconds]"
    return None


def forward_control_command(raw_line: str, sim_host: str, sim_port: int) -> str:
    """Validates and forwards a control command over TCP to the simulator."""
    err = validate_control_command(raw_line)
    if err is not None:
        return err

    clean_cmd = raw_line.strip()
    try:
        with socket.create_connection((sim_host, sim_port), timeout=2.0) as sim_sock:
            sim_sock.sendall((clean_cmd + "\n").encode("utf-8"))
            with sim_sock.makefile("r", encoding="utf-8") as reader:
                reply = reader.readline(MAX_CONTROL_LINE_BYTES).strip()
                return reply or "ERR empty reply from simulator"
    except OSError as exc:
        logger.error("Failed forwarding control command to %s:%d: %s", sim_host, sim_port, exc)
        return f"ERR simulator unreachable ({exc})"


def _handle_gateway_client(
    conn: socket.socket,
    addr: tuple[str, int],
    sim_host: str,
    sim_port: int,
    stop_event: threading.Event,
) -> None:
    with conn:
        conn.settimeout(1.0)
        idle_since = time.monotonic()
        try:
            with conn.makefile("r", encoding="utf-8", errors="replace") as reader:
                while not stop_event.is_set():
                    try:
                        line = reader.readline(MAX_CONTROL_LINE_BYTES)
                    except TimeoutError:
                        if time.monotonic() - idle_since >= 30.0:
                            break
                        continue
                    if not line:
                        break
                    idle_since = time.monotonic()
                    if not line.strip():
                        continue
                    logger.info("Control command from %s:%d: %s", addr[0], addr[1], line.strip())
                    reply = forward_control_command(line, sim_host, sim_port)
                    conn.sendall((reply + "\n").encode("utf-8"))
        except OSError as exc:
            logger.warning("Control client %s:%d disconnected: %s", addr[0], addr[1], exc)


def run_gateway_control_server(
    port: int, sim_host: str, sim_port: int, stop_event: threading.Event
) -> None:
    """Exposes a TCP control endpoint for operators and relays commands to the simulator."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server_sock:
        server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server_sock.bind(("0.0.0.0", port))
        server_sock.listen(5)
        server_sock.settimeout(1.0)
        logger.info(
            "Gateway TCP control listening on 0.0.0.0:%d -> simulator %s:%d",
            port,
            sim_host,
            sim_port,
        )

        while not stop_event.is_set():
            try:
                conn, addr = server_sock.accept()
            except TimeoutError:
                continue

            threading.Thread(
                target=_handle_gateway_client,
                args=(conn, addr, sim_host, sim_port, stop_event),
                daemon=True,
            ).start()


def main() -> None:
    settings = load_settings()
    stop_event = threading.Event()

    def handle_signal(signum: int, _frame: object) -> None:
        logger.info("Received signal %d, shutting down...", signum)
        stop_event.set()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    validator = PacketValidator()
    mqtt_client = create_mqtt_client(
        client_id_prefix="radio-gateway",
        host=settings.mqtt_host,
        port=settings.mqtt_port,
        stop_event=stop_event,
    )

    control_thread = threading.Thread(
        target=run_gateway_control_server,
        args=(
            settings.gateway_control_port,
            settings.sim_control_host,
            settings.sim_control_port,
            stop_event,
        ),
        daemon=True,
    )
    control_thread.start()

    last_status_time = time.monotonic()

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp_sock:
        udp_sock.bind((settings.udp_bind_host, settings.udp_port))
        udp_sock.settimeout(0.5)
        logger.info(
            "Gateway listening for UDP telemetry on %s:%d",
            settings.udp_bind_host,
            settings.udp_port,
        )

        while not stop_event.is_set():
            try:
                datagram, _ = udp_sock.recvfrom(4096)
                sample = validator.process_datagram(datagram)
                if sample is not None:
                    topic = f"{settings.mqtt_topic_prefix}/{sample.device_id}/metrics"
                    mqtt_client.publish(topic, sample.model_dump_json(), qos=0)
                    if sample.seq % 10 == 0:
                        logger.info(
                            "Published %s seq=%d SINR=%.1f dB Tput=%.1f Mbps Loss=%.2f%%",
                            topic,
                            sample.seq,
                            sample.sinr_db,
                            sample.throughput_mbps,
                            sample.packet_loss_pct,
                        )
            except TimeoutError:
                pass

            now_mono = time.monotonic()
            if now_mono - last_status_time >= settings.gateway_status_interval_sec:
                status = validator.snapshot_status()
                status_topic = f"{settings.mqtt_topic_prefix}/gateway/status"
                mqtt_client.publish(status_topic, status.model_dump_json(), qos=1)
                logger.info(
                    "Published %s: received=%d dropped=%d",
                    status_topic,
                    status.packets_received,
                    status.packets_dropped,
                )
                last_status_time = now_mono

    mqtt_client.loop_stop()
    mqtt_client.disconnect()
    control_thread.join(timeout=2.0)
    logger.info("Gateway stopped.")


if __name__ == "__main__":
    main()
