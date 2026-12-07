# Security

TurbineIQ is advisory software. It has no write path to a DCS, SCADA or PLC: approved commands reach the plant
simulator only, and on recorded plant data the twin produces estimates and notes, nothing else.

* Local services (MQTT, TimescaleDB, Grafana, API) bind to `127.0.0.1` by default. Change the default passwords in
  `.env` before exposing anything beyond one machine, and put the API behind authentication if you do.
* Credentials belong in `.env`, which is ignored by Git. Never commit plant data, credentials or licensed assets.
* Plant data used in a pilot stays on site; the twin runs locally.

Please report a vulnerability privately to the maintainer ([AnisX10](https://github.com/AnisX10)) rather than in a
public issue.
