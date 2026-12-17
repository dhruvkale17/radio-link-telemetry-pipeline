# Real-Time Radio-Link Telemetry Pipeline

A lightweight, containerized observability pipeline for radio-communication demonstrators (**UDP → MQTT → InfluxDB v2 → Grafana**), with a separate **TCP control channel** for live parameter tuning and fault injection.

Designed to mirror how 5G/6G testbeds and SDR demonstrators decouple high-rate physical-layer telemetry from brokered storage and real-time visualization.

---

## Architecture

```mermaid
flowchart LR
    SIM["Radio Simulator<br/>(Python, 5–10 Hz)"]
    GW["Telemetry Gateway<br/>(Validation + Drop Counter)"]
    MQTT["Eclipse Mosquitto<br/>(MQTT Broker :1883)"]
    ING["InfluxDB Ingestor<br/>(Python Batch Writer)"]
    DB[("InfluxDB v2<br/>Time-Series DB")]
    GF["Grafana<br/>(Auto-Provisioned UI :3000)"]
    OP["Operator / CLI<br/>(nc localhost 9000)"]

    SIM -- "UDP :5005<br/>JSON Telemetry" --> GW
    GW -- "MQTT Pub<br/>demo/<id>/metrics &amp; status" --> MQTT
    MQTT -- "MQTT Sub" --> ING
    ING -- "Flux / Line Protocol" --> DB
    DB -- "Flux Queries" --> GF
    OP -- "TCP :9000<br/>set_rate / inject_degradation" --> GW
    GW -- "TCP :9001<br/>Forwarded Control" --> SIM
```

### Design Highlights
- **UDP for telemetry, TCP for control**: Telemetry is sent as fire-and-forget JSON datagrams over UDP (minimal overhead, no head-of-line blocking), while operator commands (`set_rate`, `inject_degradation`) use a line-based TCP socket with `OK`/`ERR` acknowledgments.
- **Schema & physical-range validation**: The gateway validates every UDP packet with Pydantic (`extra="forbid"`, 3GPP-inspired bounds on RSRP, SINR, throughput, latency, packet loss) and tracks `packets_received` vs. `packets_dropped`.
- **Correlated link physics**: RSRP follows a mean-reverting shadowing walk; SINR tracks RSRP above the noise floor; throughput scales via a Shannon-like capacity curve; and low-SINR bursts trigger realistic latency and packet-loss spikes.
- **Zero-click Grafana provisioning**: Datasource and dashboard JSON are mounted into Grafana on startup so `http://localhost:3000` opens directly to the live dashboard.

---

## Quick Start

### 1. Start the full stack
```bash
cp .env.example .env
docker compose up --build
```
> **Note:** InfluxDB initializes its org, bucket, and token only on the first run when the `influxdb_data` volume is empty. If you edit `INFLUXDB_TOKEN` or `INFLUXDB_BUCKET` in `.env` later, reset volumes with `docker compose down -v` before starting again.

### 2. Open Grafana
Visit **[http://localhost:3000](http://localhost:3000)** (default login: `admin` / `admin`).  
The **Radio Link Demonstrator — Live Telemetry** dashboard loads automatically with a `1s` refresh rate and a **Device** filter dropdown for multi-UE setups.

### 3. Send live TCP control commands
```bash
# Increase sampling rate to 10 Hz
echo "set_rate 10" | nc localhost 9000

# Trigger a 5-second interference / handover degradation burst
echo "inject_degradation 5" | nc localhost 9000
```

### 4. Inspect live MQTT traffic (optional)
```bash
docker compose exec mosquitto mosquitto_sub -t "demo/#" -v
```

### 5. Run unit tests
```bash
docker compose run --rm --no-deps gateway pytest -v
```
*(Or locally in a virtualenv: `pip install -r requirements.txt && pytest -v`.)*

---

## Topic & Message Format

### Telemetry: `demo/<device_id>/metrics`
Published on every valid UDP datagram:

```json
{
  "device_id": "ue-01",
  "timestamp": 1734340000.123,
  "seq": 42,
  "rsrp_dbm": -78.45,
  "sinr_db": 19.32,
  "throughput_mbps": 225.18,
  "latency_ms": 5.12,
  "packet_loss_pct": 0.04
}
```

| Field | Type | Allowed Range | Description |
| :--- | :--- | :--- | :--- |
| `device_id` | `string` | `^[a-zA-Z0-9_-]+$` | Radio node / UE identifier |
| `timestamp` | `float` | `2020–2100` (epoch s) | Unix epoch seconds (rejects unsynced 1970 clocks) |
| `seq` | `int` | `>= 0` | Monotonic sequence number |
| `rsrp_dbm` | `float` | `[-140.0, -40.0]` | Reference Signal Received Power (dBm) |
| `sinr_db` | `float` | `[-20.0, 50.0]` | Signal-to-Interference-plus-Noise Ratio (dB) |
| `throughput_mbps` | `float` | `[0.0, 10000.0]` | Downlink throughput (Mbit/s) |
| `latency_ms` | `float` | `[0.0, 5000.0]` | Round-trip latency (ms) |
| `packet_loss_pct` | `float` | `[0.0, 100.0]` | Packet loss (%) |

### Gateway Health: `demo/gateway/status`
Published every `GATEWAY_STATUS_INTERVAL_SEC` (default `5.0s`):

```json
{
  "timestamp": 1734340005.0,
  "packets_received": 250,
  "packets_dropped": 2
}
```

---

## Dashboard Screenshot

![Live Radio Link Dashboard](docs/screenshots/dashboard_overview.png)

*Auto-provisioned Grafana dashboard showing live KPIs, correlated RF degradation bursts dipping below the `5 dB` SINR threshold (red zone), throughput drops, latency/packet-loss spikes, and cumulative gateway packet health (`received` vs. `dropped`).*

---

## Extending to a Real SDR / 6G Testbed

Because the gateway consumes standard JSON over UDP (`UDP_PORT=5005`), you can replace `simulator` with any hardware or software-defined radio source without modifying the broker, ingestor, or dashboard:

1. **GNU Radio / USRP**: Add an Embedded Python Block (or ZMQ-to-UDP bridge) that computes SNR/RSRP from IQ samples and sends the JSON schema above to `<gateway-host>:5005`.
2. **srsRAN / OpenAirInterface**: Tail the gNB/UE MAC/PHY KPI logs or E2/RIC stats and forward each TTI/period report as a UDP datagram with a unique `device_id` (e.g., `ue-01`, `ue-02`).
3. **Multi-UE scaling**: Run multiple senders with distinct `device_id` values; the MQTT wildcard subscription (`demo/+/metrics`) and InfluxDB `device_id` tag handle multiple UEs out of the box.

---

## What I Learned

- **Protocol separation matters**: Keeping high-rate telemetry on UDP avoids TCP retransmission stalls, while a lightweight TCP channel gives reliable, acknowledged control over the demonstrator.
- **Defensive ingestion at the edge**: Validating schemas and physical bounds at the gateway prevents corrupt testbed frames from polluting time-series storage and surfaces link/parser health via drop counters.
- **Infrastructure-as-Code observability**: Provisioning Mosquitto, InfluxDB v2, and Grafana declaratively in Docker makes lab demonstrator setups reproducible across machines with a single `docker compose up`.
