"""Radio-link telemetry simulator (UDP data plane + TCP control listener)."""

import logging
import math
import random
import signal
import socket
import threading
import time

from src.config import load_settings
from src.models import TelemetrySample

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] simulator: %(message)s",
)
logger = logging.getLogger(__name__)

MIN_RATE_HZ = 1.0
MAX_RATE_HZ = 50.0
MIN_DEGRADATION_SEC = 0.5
MAX_DEGRADATION_SEC = 60.0
MAX_CONTROL_LINE_BYTES = 1024


class RadioChannelSimulator:
    """Generates correlated radio-link metrics with drift and degradation bursts."""

    def __init__(self, device_id: str, sample_rate_hz: float) -> None:
        self.device_id = device_id
        self._lock = threading.Lock()
        self._sample_rate_hz = max(MIN_RATE_HZ, min(MAX_RATE_HZ, sample_rate_hz))
        self._degradation_until = 0.0

        self._seq = 0
        self._baseline_rsrp_dbm = -78.0
        self._noise_floor_dbm = -98.0

    @property
    def sample_rate_hz(self) -> float:
        with self._lock:
            return self._sample_rate_hz

    def set_rate(self, rate_hz: float) -> float:
        if not math.isfinite(rate_hz) or not (MIN_RATE_HZ <= rate_hz <= MAX_RATE_HZ):
            raise ValueError(f"rate must be between {MIN_RATE_HZ} and {MAX_RATE_HZ} Hz")
        with self._lock:
            self._sample_rate_hz = rate_hz
            return self._sample_rate_hz

    def inject_degradation(self, duration_sec: float = 5.0, now: float | None = None) -> float:
        if not math.isfinite(duration_sec) or not (
            MIN_DEGRADATION_SEC <= duration_sec <= MAX_DEGRADATION_SEC
        ):
            raise ValueError(
                f"duration must be between {MIN_DEGRADATION_SEC} and {MAX_DEGRADATION_SEC} seconds"
            )
        ts = time.time() if now is None else now
        with self._lock:
            self._degradation_until = max(self._degradation_until, ts + duration_sec)
        return duration_sec

    def next_sample(self, now: float | None = None) -> TelemetrySample:
        ts = time.time() if now is None else now

        with self._lock:
            rate_hz = self._sample_rate_hz
            is_degraded = ts < self._degradation_until

        dt = 1.0 / rate_hz

        # Occasional spontaneous handover / interference burst (~3% chance per second)
        if not is_degraded and random.random() < (0.03 * dt):
            duration = random.uniform(3.0, 6.0)
            self.inject_degradation(duration, now=ts)
            is_degraded = True
            logger.info("Spontaneous link degradation event started (%.1fs)", duration)

        # Rate-invariant Ornstein-Uhlenbeck shadowing drift around -78 dBm
        # Drift scales with dt; diffusion noise scales with sqrt(dt)
        self._baseline_rsrp_dbm += (
            0.4 * (-78.0 - self._baseline_rsrp_dbm) * dt
            + random.gauss(0.0, 0.9 * math.sqrt(dt))
        )
        self._baseline_rsrp_dbm = max(-105.0, min(-55.0, self._baseline_rsrp_dbm))

        if is_degraded:
            rsrp = self._baseline_rsrp_dbm - random.uniform(12.0, 18.0)
            interference_db = random.uniform(10.0, 16.0)
        else:
            rsrp = self._baseline_rsrp_dbm + random.gauss(0.0, 0.8)
            interference_db = 0.0

        rsrp = max(-140.0, min(-40.0, rsrp))

        # SINR follows RSRP above noise floor minus any interference burst
        sinr = (rsrp - self._noise_floor_dbm) - interference_db + random.gauss(0.0, 1.0)
        sinr = max(-20.0, min(50.0, sinr))

        # Throughput derived from Shannon-like spectral efficiency: B_eff * log2(1 + SINR_linear)
        sinr_linear = 10.0 ** (sinr / 10.0)
        throughput = 35.0 * math.log2(1.0 + sinr_linear) + random.gauss(0.0, 2.5)
        throughput = max(0.0, min(1000.0, throughput))

        # Low SINR triggers HARQ retransmissions -> higher latency and packet loss
        if sinr >= 10.0:
            latency = 5.0 + random.gauss(0.0, 0.6)
            packet_loss = max(0.0, random.gauss(0.05, 0.08))
        else:
            deficit = 10.0 - sinr
            latency = 5.0 + deficit * 2.8 + random.uniform(0.0, 5.0)
            packet_loss = (deficit ** 1.4) * 0.6 + random.uniform(0.0, 1.5)

        latency = max(0.5, min(5000.0, latency))
        packet_loss = max(0.0, min(100.0, packet_loss))

        sample = TelemetrySample(
            device_id=self.device_id,
            timestamp=round(ts, 3),
            seq=self._seq,
            rsrp_dbm=round(rsrp, 2),
            sinr_db=round(sinr, 2),
            throughput_mbps=round(throughput, 2),
            latency_ms=round(latency, 2),
            packet_loss_pct=round(packet_loss, 2),
        )
        self._seq += 1
        return sample

    def execute_command(self, raw_line: str) -> str:
        parts = raw_line.strip().split()
        if not parts:
            return "ERR empty command"

        cmd = parts[0].lower()
        try:
            if cmd == "set_rate":
                if len(parts) != 2:
                    return "ERR usage: set_rate <hz>"
                new_rate = self.set_rate(float(parts[1]))
                logger.info("Control command applied: sample_rate_hz=%.1f", new_rate)
                return f"OK rate={new_rate:.1f}"

            if cmd == "inject_degradation":
                if len(parts) > 2:
                    return "ERR usage: inject_degradation [seconds]"
                duration = float(parts[1]) if len(parts) == 2 else 5.0
                applied = self.inject_degradation(duration)
                logger.info("Control command applied: inject_degradation=%.1fs", applied)
                return f"OK degradation={applied:.1f}s"
        except ValueError as exc:
            return f"ERR {exc}"

        return f"ERR unknown command '{cmd}'"


def _handle_control_client(
    conn: socket.socket, sim: RadioChannelSimulator, stop_event: threading.Event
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
                        if time.monotonic() - idle_since >= 10.0:
                            break
                        continue
                    if not line:
                        break
                    idle_since = time.monotonic()
                    if not line.strip():
                        continue
                    response = sim.execute_command(line)
                    conn.sendall((response + "\n").encode("utf-8"))
        except OSError as exc:
            logger.warning("Control client error: %s", exc)


def run_control_server(
    sim: RadioChannelSimulator, port: int, stop_event: threading.Event
) -> None:
    """Listens for TCP control commands forwarded by the gateway."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server_sock:
        server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server_sock.bind(("0.0.0.0", port))
        server_sock.listen(5)
        server_sock.settimeout(1.0)
        logger.info("Simulator TCP control listening on 0.0.0.0:%d", port)

        while not stop_event.is_set():
            try:
                conn, _ = server_sock.accept()
            except TimeoutError:
                continue

            threading.Thread(
                target=_handle_control_client,
                args=(conn, sim, stop_event),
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

    sim = RadioChannelSimulator(
        device_id=settings.device_id,
        sample_rate_hz=settings.sample_rate_hz,
    )

    control_thread = threading.Thread(
        target=run_control_server,
        args=(sim, settings.sim_control_port, stop_event),
        daemon=True,
    )
    control_thread.start()

    target = (settings.udp_target_host, settings.udp_port)
    logger.info(
        "Sending UDP telemetry for device '%s' to %s:%d at %.1f Hz",
        settings.device_id,
        settings.udp_target_host,
        settings.udp_port,
        sim.sample_rate_hz,
    )

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp_sock:
        while not stop_event.is_set():
            tick_start = time.monotonic()
            sample = sim.next_sample()
            payload = sample.model_dump_json().encode("utf-8")
            try:
                udp_sock.sendto(payload, target)
            except OSError as exc:
                logger.warning("UDP send failed (%s:%d): %s", *target, exc)

            if sample.seq % 25 == 0:
                logger.info(
                    "Sent seq=%d RSRP=%.1f dBm SINR=%.1f dB Tput=%.1f Mbps",
                    sample.seq,
                    sample.rsrp_dbm,
                    sample.sinr_db,
                    sample.throughput_mbps,
                )

            interval = 1.0 / sim.sample_rate_hz
            remaining = max(0.0, interval - (time.monotonic() - tick_start))
            stop_event.wait(remaining)

    control_thread.join(timeout=2.0)
    logger.info("Simulator stopped.")


if __name__ == "__main__":
    main()
