#!/usr/bin/env python3

import time
import logging
from pysnmp.hlapi import (
    getCmd, SnmpEngine, CommunityData, UdpTransportTarget,
    ContextData, ObjectType, ObjectIdentity,
)
from prometheus_client import start_http_server, Gauge, Info

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

# Config
MODEM_HOST = "192.168.100.1"
SNMP_COMMUNITY = "public"
POLL_INTERVAL = 30  # seconds
EXPORTER_PORT = 9116


# todo check support for DOCS-IF-MIB (1.3.6.1.2.1.10.127) for RF metrics
OIDS = {
    "sysUpTime":        "1.3.6.1.2.1.1.3.0",         # in hundredths of a second
    "ifInOctets_1":     "1.3.6.1.2.1.2.2.1.10.1",    # ifInOctets and ifOutOctets are SNMP counters (they wrap)
    "ifOutOctets_1":    "1.3.6.1.2.1.2.2.1.16.1",      # here I'm exposing them as Gauges holding the raw counter value
    "ifSpeed_1":        "1.3.6.1.2.1.2.2.1.5.1",       # and Prometheus's rate() / irate() will compute per-second rates correctly
    # "docsIfDownChannelPower": "1.3.6.1.2.1.10.127.1.1.1.1.6.3",
    # "docsIfSigQSignalNoise":  "1.3.6.1.2.1.10.127.1.1.4.1.5.3",
}

# metrics for Prometheus
modem_uptime = Gauge("modem_uptime_seconds", "Modem uptime in seconds")
modem_if_in_octets = Gauge("modem_if_in_octets_total", "Inbound octets", ["ifindex"])
modem_if_out_octets = Gauge("modem_if_out_octets_total", "Outbound octets", ["ifindex"])
modem_if_speed = Gauge("modem_if_speed_bps", "Interface speed in bps", ["ifindex"])
modem_scrape_ok = Gauge("modem_scrape_success", "1 if last scrape succeeded")


def snmp_get(oids: dict[str, str]) -> dict[str, int | str | None]:
    """Poll a dict of {name: oid} and return {name: value}."""
    results = {}
    obj_types = [ObjectType(ObjectIdentity(oid)) for oid in oids.values()]

    error_indication, error_status, error_index, var_binds = next(
        getCmd(
            SnmpEngine(),
            CommunityData(SNMP_COMMUNITY),
            UdpTransportTarget((MODEM_HOST, 161), timeout=5, retries=1),
            ContextData(),
            *obj_types,
        )
    )

    if error_indication:
        raise RuntimeError(f"SNMP error: {error_indication}")
    if error_status:
        raise RuntimeError(
            f"SNMP error at {error_index}: {error_status.prettyPrint()}"
        )

    names = list(oids.keys())
    for i, var_bind in enumerate(var_binds):
        _, value = var_bind
        results[names[i]] = int(value) if hasattr(value, "__int__") else str(value)

    return results


def poll_and_update():
    try:
        data = snmp_get(OIDS)
        if "sysUpTime" in data:
            modem_uptime.set(data["sysUpTime"] / 100.0)
        if "ifInOctets_1" in data:
            modem_if_in_octets.labels(ifindex="1").set(data["ifInOctets_1"])
        if "ifOutOctets_1" in data:
            modem_if_out_octets.labels(ifindex="1").set(data["ifOutOctets_1"])
        if "ifSpeed_1" in data:
            modem_if_speed.labels(ifindex="1").set(data["ifSpeed_1"])
        modem_scrape_ok.set(1)
        log.info("scrape: uptime=%.0fs, in=%s, out=%s",
                 data.get("sysUpTime", 0) / 100.0,
                 data.get("ifInOctets_1"), data.get("ifOutOctets_1"))
    except Exception:
        modem_scrape_ok.set(0)
        log.exception("SNMP scrape failed")


def main():
    start_http_server(EXPORTER_PORT)
    log.info("Listening on :%d", EXPORTER_PORT)
    while True:
        poll_and_update()
        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    main()
