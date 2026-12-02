# PTPv2 on Orange Pi Zero 3 with DietPi

**PTP is supported only through the Orange Pi's wired Ethernet port (`eth0`).** On the tested DietPi installation, Ethernet reported software transmit and receive timestamps. The Wi-Fi driver lacked transmit timestamps, and the USB GPS connection recorded zero PPS pulses during inspection.

LinuxPTP distributes the system time maintained by Chrony. Chrony can use the GT‑U7 USB GPS or the configured NTP backup. The PTP service uses software timestamps and announces clock class 248 with unknown accuracy (`0xFE`). The serial GPS delay still affects the absolute time.

## Check the connection

1. On a fresh DietPi system, follow the [GPS/NTP installation guide](README.md) first. On an existing system, confirm that Chrony is running with `chronyc tracking`.
2. Connect an Ethernet cable between the Orange Pi and the network or VLAN that contains the PTP client. Enable Ethernet in DietPi and assign it an IPv4 address for UDPv4. Use the local console if a network change may interrupt an existing Wi-Fi SSH session.
3. Use the complete release folder on DietPi. Run the following commands as root from that folder.

```bash
apt-get update
apt-get install --no-install-recommends linuxptp ethtool iproute2 python3
python3 ptp.py check --interface eth0
```

For a temporary Layer 2 test without an Ethernet IP address, run `ip link set dev eth0 up` and then `python3 ptp.py check --interface eth0 --transport L2`. Configure Ethernet in DietPi if the link should come up after reboot.

## Install the PTP service

```bash
python3 ptp.py install --interface eth0
python3 ptp.py status
```

The default is PTPv2.0, UDP/IPv4 multicast, E2E delay measurement and domain 0. UDP uses ports 319 and 320. Add `--transport L2` to use direct Ethernet transport or `--domain 24` to choose another domain. The client must use the same transport, delay mechanism and domain. Use a separate test domain on a network that already carries PTP.

The installer creates `/etc/gps-ptp.conf` and `/etc/systemd/system/gps-ptp.service`. It waits for the PTP port to become a server before enabling the unit at boot. At startup the unit waits for Chrony to synchronize. The status command reads the Chrony reference, PTP port state, Grandmaster ID and time properties.

LinuxPTP uses the arbitrary timescale in software timestamping mode, which carries the system's UTC-based time in this setup. Check that the client accepts this timescale and the default IEEE 1588 profile. [LinuxPTP ptp4l manual](https://manpages.debian.org/trixie/linuxptp/ptp4l.8.en.html)

## Dashboard status

Install or update the dashboard with `install.py`. When `gps-ptp.service` is active, its status timer refreshes the PTP panel about every five seconds. The panel reports Ethernet carrier, transport, domain, clock properties and packet counters where available. To diagnose a missing panel, check `systemctl status gps-ptp-status.timer` and `journalctl -u gps-ptp-status.service`.

The **PTP clients** panel records PTPv2 Delay Requests observed on the configured Ethernet interface and domain. Its source address is the MAC address in Layer 2 mode or the IPv4 address in UDP mode. Counts cover the current observer run. The list retains clients seen in the last 24 hours, up to 256 devices. Devices that only listen for multicast do not appear. A listed request confirms traffic at the server interface. Verify the Grandmaster ID on the client to confirm which source it sees.

When the Ethernet link is down, the panel shows **Waiting for Ethernet link**. To diagnose the observer, run `systemctl status gps-ptp-clients.service` and `journalctl -u gps-ptp-clients.service`. The PTP status timer and observer run alongside the optional PTP service.

## Verify from a wired Linux client

Install LinuxPTP on the client and replace `enp1s0` with its Ethernet interface. The following test receives PTP without adjusting the client clock.

```bash
sudo ptp4l -i enp1s0 -S -s -4 -E -m --free_running 1 --domainNumber 0 --ptp_minor_version 0
```

Use `-2` for Layer 2 and set the domain to match the server. Look for `selected best master clock` with the same Grandmaster ID as in the server's status. To inspect traffic directly, use `sudo tcpdump -ni enp1s0 'udp port 319 or udp port 320'` for UDPv4 or `sudo tcpdump -eni enp1s0 'ether proto 0x88f7'` for Layer 2. Measuring absolute accuracy requires an independent time reference.

## Troubleshoot or stop

```bash
ip -br link show dev eth0
ethtool -T eth0
chronyc tracking
journalctl -b -u gps-ptp.service --no-pager -n 40
```

To turn off PTP, run `systemctl disable --now gps-ptp.service`. To change the PTP transport or domain, stop the service, update `/etc/gps-ptp.conf`, and start the service again. To uninstall completely, remove the two files created by the PTP installer and run `systemctl daemon-reload`.
