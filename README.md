# GPS, NTP & PTP on Orange Pi Zero 3 with DietPi

Set up a local NTP server on **DietPi** with a **GT‑U7 GPS receiver** connected over USB. The package includes the installer, dashboard source code and systemd units that start the services after a reboot.

The dashboard shows GPS fix status, satellites, signal strength, GPS time in UTC and the server's local time. You can manage external NTP backup servers and choose which source Chrony should prefer. DietPi serves NTP to network devices on **UDP 123**. The dashboard uses **TCP 80**.

The original setup ran DietPi v10.9.3 with Debian 13 on ARM64, gpsd 3.25 and Chrony 4.6.1. The installer targets a fresh or equivalent DietPi installation with these packages. Use your own network addresses and passwords.

## Dashboard history

The dashboard puts GPS, NTP, PTP and satellite status at the top. Use the theme button to switch between light and dark. The browser remembers your choice.

The dashboard records one Chrony measurement per minute for the last 24 hours. **Clock history** shows the clock offset and estimated uncertainty on separate scales. Choose 1, 6 or 24 hours to inspect them. Gaps indicate missing or unsynchronised measurements. Dashed lines mark changes in time source.

The **Event log** records changes in GPS fix, active time source and wired Ethernet link. The dashboard service saves history locally, including while the browser is closed, and keeps it across restarts.

## NTP and PTP clients

- **NTP clients** lists the IP addresses of devices that sent NTP requests, the request and drop counts, and the most recent request. Chrony's local loopback requests are omitted. The panel refreshes about every five seconds.
- **PTP clients** lists the source port ID, address, count and last request for PTPv2 Delay Requests observed on the configured Ethernet interface and domain. Layer 2 shows the source MAC address. UDP/IPv4 shows the source IPv4 address. The panel refreshes every five seconds.
- The PTP list is available with the optional wired PTP service. Clients that only listen for multicast do not appear. Compare the Grandmaster ID on the client and the server to verify reception.

Install or update on DietPi with `install.py`. Check the NTP timer with `systemctl status gps-ntp-clients.timer` and the optional PTP observer with `systemctl status gps-ptp-clients.service`. See [the PTP guide](PTP.md#dashboard-status) for an Ethernet client test.

## What's new in v1.5.0

The dashboard now shows PTPv2 link and port state, transport, domain, clock details and packet counters. The installer adds a read-only status service that runs while PTP is enabled. GPS/NTP-only setups do not poll PTP. **PTP requires wired Ethernet (`eth0`).**

## What's new in v1.4.0

This release adds an optional PTPv2 server that distributes the system time maintained by Chrony. **PTP is supported only through the Orange Pi's wired Ethernet port (`eth0`).** The default is UDP/IPv4 multicast with E2E and domain 0. Direct Layer 2 Ethernet transport is also available.

Follow the [PTP installation and verification guide](PTP.md) once GPS/NTP is running. An existing installation can add PTP by following that guide. The PTP installer adds a separate service, configuration and status command.

## What's new in v1.3.0

- **Clock measurements** shows the current system clock offset, the last Chrony offset, RMS offset, source uncertainty, clock drift correction and the last reference update.
- The GPS receipt comparison and receiver's reported timestamp error are shown when available.
- The satellite table adds PRN, azimuth, elevation and health when reported. The sky map shows HDOP, PDOP and TDOP when available.

[Previous release notes](https://github.com/Blatancic/OrangePi-zero-3-and-GT-U7-GPS-module/releases/tag/v1.2.0)

## Dashboard preview

![Dashboard in light mode with GPS, NTP and PTP status, separate clock history charts and an event log](dashboard-history.png)

The preview uses example measurements and identifiers.

![PTPv2 dashboard waiting for the wired Ethernet link](dashboard-ptp.png)

The PTP panel shows a Layer 2 setup waiting for Ethernet carrier. The Grandmaster ID is masked in this preview.

## Hardware and network

| Component | Original setup |
| --- | --- |
| Computer | Orange Pi Zero 3 with DietPi on a microSD card |
| GPS | GT‑U7 with a USB data connection. Linux identified it as **u-blox 7**, USB ID `1546:01a7`, on `/dev/ttyACM0`. |
| Power and network | Suitable power supply and Wi‑Fi or Ethernet |
| Purchase links | [AliExpress 32832919409](https://www.aliexpress.com/item/32832919409.html) and [AliExpress 1005012339582637](https://www.aliexpress.com/item/1005012339582637.html) |

The purchase links came with the original setup. The product descriptions could not be verified. The USB ID above was read from the working device.

| Example value | What to use |
| --- | --- |
| `192.168.1.50` | Your DietPi server's IPv4 address |
| `/dev/ttyACM0` | The Linux device for your GPS receiver |
| `2.debian.pool.ntp.org` | The external NTP pool selected as the initial backup |
| `Europe/Copenhagen` | Example DietPi time zone. The measurement timer uses Denmark time. |

Reserve the server's IP address in your router's DHCP settings if possible. Anyone who can reach the dashboard can read its status. Editing requires the dashboard administrator password and the configured dashboard URL. Use this setup on a trusted network because HTTP on port 80 is unencrypted. Keep TCP 80 and UDP 123 behind your router unless you have separately planned for public access.

## 1. Prepare DietPi on a microSD card

1. Download **DietPi for Orange Pi Zero 3** and write the image to a microSD card. This erases the card. Open the boot partition on your computer. [DietPi hardware and downloads](https://dietpi.com/docs/hardware/)
2. Open `dietpi.txt` and adjust the existing settings as shown below. Set `AUTO_SETUP_NET_WIFI_ENABLED=0` if you only use Ethernet.
3. Choose a unique password at first login, or set it in `AUTO_SETUP_GLOBAL_PASSWORD` before first boot. Keep the filled-in file on your computer. [DietPi installation guide](https://dietpi.com/docs/install/)

```ini
AUTO_SETUP_KEYBOARD_LAYOUT=dk
AUTO_SETUP_TIMEZONE=Europe/Copenhagen
AUTO_SETUP_NET_ETHERNET_ENABLED=1
AUTO_SETUP_NET_WIFI_ENABLED=1
AUTO_SETUP_NET_WIFI_COUNTRY_CODE=DK
AUTO_SETUP_NET_USESTATIC=0
AUTO_SETUP_DHCP_TO_STATIC=0
AUTO_SETUP_SSH_SERVER_INDEX=-1
SOFTWARE_DISABLE_SSH_PASSWORD_LOGINS=0
```

`AUTO_SETUP_KEYBOARD_LAYOUT=dk` selects the Danish keyboard layout for the local console. `AUTO_SETUP_TIMEZONE` sets the system time zone. The two DHCP settings let the router assign the address after first boot as well. `AUTO_SETUP_NET_WIFI_COUNTRY_CODE=DK` sets the Wi‑Fi country to Denmark. Use your own country's code if you are setting this up elsewhere. `AUTO_SETUP_SSH_SERVER_INDEX=-1` selects Dropbear. `SOFTWARE_DISABLE_SSH_PASSWORD_LOGINS=0` allows password-based SSH login, including for `root`. [DietPi SSH documentation](https://dietpi.com/docs/software/ssh/)

If you use Wi‑Fi, edit **Entry 0** in `dietpi-wifi.txt`. This example applies to WPA2 Personal or the WPA2 mode of a mixed WPA2/WPA3 Personal network. The network name is case-sensitive.

```bash
aWIFI_SSID[0]='YOUR_WIFI_NAME'
aWIFI_KEY[0]='YOUR_WIFI_PASSWORD'
aWIFI_KEYMGR[0]='WPA-PSK'
```

## 2. Boot DietPi and find the server address

Connect the GT‑U7 to a USB data port, insert the microSD card and start the Orange Pi. Wait for DietPi's first-boot setup to finish. Find the address in your router's DHCP lease list. Open an SSH session from your computer using a terminal or SecureCRT. The system commands in this guide run in a root shell.

```bash
ssh root@192.168.1.50
ip -4 -br addr
ip -4 route
timedatectl status
```

Run `ssh` on your computer and the next three commands on DietPi. Confirm the server's address and the `Europe/Copenhagen` time zone. Use your own IP addresses throughout the rest of the guide.

## 3. Check the USB receiver

```bash
apt-get update
apt-get install --no-install-recommends usbutils
lsusb
ls -l /dev/serial/by-id/
ls -l /dev/ttyACM* /dev/ttyUSB* 2>/dev/null
dmesg | grep -Ei 'u-blox|ttyACM|ttyUSB|cdc_acm' | tail -20
```

On the original device, `lsusb` showed u-blox 7 with ID `1546:01a7`, and `dmesg` showed that `cdc_acm` had created `ttyACM0`. A different USB interface may appear as `/dev/ttyUSB0`. Use the device you find as `--gps-device` in step 5. Give the antenna a clear view of the sky while it acquires its first fix.

## 4. Install the packages and copy the project

Run these commands on **DietPi**.

```bash
apt-get update
apt-get install --no-install-recommends chrony gpsd python3 curl
systemctl is-active systemd-timesyncd.service
dpkg-query -W chrony gpsd
```

Chrony takes over time synchronisation. APT normally removes `systemd-timesyncd` when installing Chrony, so an `inactive` or `unknown` status for the previous service is expected. If it reports `active`, run `systemctl disable --now systemd-timesyncd.service`. The installer requires **Chrony 4.6+** and **gpsd 3.25+** for the serial GPS socket. These versions are available on DietPi installations based on Debian 13. [Debian Chrony package](https://packages.debian.org/trixie/chrony), [Debian gpsd package](https://packages.debian.org/trixie/gpsd), [Chrony GPS documentation](https://chrony-project.org/faq.html)

Download the project on GitHub using **Code → Download ZIP**, then extract it. Open [README.md](README.md) for the Markdown version or [Guide.html](Guide.html) for the standalone browser version.

On **your computer**, open a terminal in the extracted project folder. Run this command with your server's address. It transfers the project over SSH and extracts it into `/opt/gps-ntp-setup` on DietPi.

```bash
tar --exclude=.git -czf - . | ssh root@192.168.1.50 'mkdir -p /opt/gps-ntp-setup && tar -xzf - -C /opt/gps-ntp-setup'
```

## 5. Install GPS, NTP and the dashboard

Run these commands on **DietPi**.

```bash
cd /opt/gps-ntp-setup
python3 install.py --help
python3 install.py \
  --server-ip 192.168.1.50 \
  --gps-device /dev/ttyACM0
```

The installer checks that the server owns the specified IP address, the GPS serial device exists and TCP port 80 is either available or held by the existing GPS dashboard. It installs the dashboard and systemd units, copies existing configuration files to `/var/backups/gps-ntp/`, validates the configuration and starts the services. If installation fails, it attempts to restore the previous files and service states.

After a successful first installation, copy the generated **dashboard administrator password** from the terminal to your password manager. The installer uses Python's `secrets.token_urlsafe(18)` to generate a 24-character password from 18 random bytes. The server saves a salted PBKDF2-SHA256 verifier with 600,000 iterations in a root-only file. Subsequent installations retain the password.

The default command follows the original setup and allows NTP requests from any address that can reach the device. To limit NTP access to a particular network, add an option such as `--ntp-allow 192.168.1.0/24`. Repeat the option for multiple subnets. The dashboard continues to listen on TCP 80. [Chrony NTP access controls](https://chrony-project.org/doc/4.6/chrony.conf.html#allow)

| File or directory | What the installer configures |
| --- | --- |
| `/etc/default/gpsd` | Sets `DEVICES="/dev/ttyACM0"` and `GPSD_OPTIONS="-n"` so gpsd opens the receiver immediately, even without clients. |
| `/etc/systemd/system/gpsd.service.d/chrony.conf` | Starts Chrony before gpsd and restarts gpsd with Chrony so gpsd can reconnect to Chrony's socket. |
| `/boot/dietpi.txt` | Sets `CONFIG_NTP_MODE=0` to turn off DietPi's own time synchronisation at boot. Chrony manages the system clock. |
| `/etc/chrony/chrony.conf` | Moves control of the external NTP backup from the main configuration's default Debian pool to the dashboard configuration. |
| `/etc/chrony/conf.d/gps-lan.conf` | Configures the GPS socket with reference ID `GPS` and sets NTP access rules. |
| `/etc/chrony/sources.d/dashboard-backup.sources` | Stores the backup list and source preference and declares the external source Chrony loads. |
| `/etc/default/gps-dashboard` | Stores the GPS device and the dashboard HTTP address. |
| `/etc/default/gps-dashboard-admin` | Stores the password verifier. Only root can read the file. |
| `/opt/gps-dashboard/` | Holds the web server, HTML dashboard and helper that updates Chrony. |

With the defaults, the initial contents of `gps-lan.conf` are as follows.

```text
refclock SOCK /run/chrony.clk.ttyACM0.sock refid GPS poll 3 precision 1e-1 delay 0.6 prefer
allow
```

`poll 3` sets an eight-second interval for Chrony to process GPS measurements. `precision 1e-1` and `delay 0.6` tell Chrony how to account for uncertainty in serial GPS timestamps. They do not specify the measured clock offset. With `prefer`, Chrony prioritises GPS when the source is usable. Selecting the backup-first option moves that preference to the selected external source. [Chrony reference clock configuration](https://chrony-project.org/doc/4.6/chrony.conf.html#refclock)

## 6. Verify time on DietPi and from a client

Run these commands on DietPi.

```bash
systemctl is-active chrony.service gpsd.service gps-dashboard.service
chronyc -n sources -v
chronyc tracking
chronyc -n sourcestats
ss -lun 'sport = :123'
ss -ltn 'sport = :80'
curl -fsS http://127.0.0.1/api/status
```

When GPS is active, the source list should show `#* GPS`. The tracking output should show `Reference ID: 47505300 (GPS)`, `Stratum: 1` and `Leap status: Normal`. Chrony may need time to collect enough measurements to select the preferred source. If the receiver has a GPS fix and Chrony still has not selected it, check the dashboard's source preference and see the troubleshooting section.

On **another device** on the network with Python 3, open a terminal in the extracted project folder and run the client check.

```bash
python3 ntp-probe.py 192.168.1.50
```

The script sends an NTPv4 request to UDP 123 and validates the response. With GPS active, expect `stratum 1` and `reference GPS`. The script reads the server's time without setting the client clock. Repeat the test from each relevant VLAN. The router must provide a route to DietPi, and the firewall must allow UDP 123 and TCP 80 where needed.

## 7. Use the dashboard and select a time source

1. Open `http://192.168.1.50/` with your server's actual address. GPS time in UTC appears to the left of **Server local time**. Both use `dd/mm/yyyy hh:mm:ss`. The local clock and **Last updated** follow the time zone configured on DietPi, including daylight saving changes. Run `timedatectl status` on DietPi to check it.
2. On any device, open **NTP backup**, enter the administrator password and select **Unlock editing**. After unlocking, add a server by hostname or IP address. Click **Use as backup** to save the choice to Chrony. Select another server before removing the current backup.
3. Choose **GPS first** to prioritise GPS or **Backup first** to prioritise the selected external NTP source. Chrony can use the other source if the preferred one is unavailable. **Active NTP time source** shows the source Chrony is actually using. A new source must be reachable and return valid responses before it can become active.

The dashboard sends changes through a local Unix socket to a systemd helper. The helper updates the configuration and applies the choice with `chronyc reload sources`, `chronyc selectopts` and `chronyc reselect`. Saved choices survive a reboot. [Chrony administration commands](https://chrony-project.org/doc/4.6/chronyc.html)

To change or reset the dashboard password, run the following command in an interactive DietPi terminal. Enter a new password of 16 to 128 printable ASCII characters without spaces, then enter it again to confirm. The command restarts the dashboard. Open the page again and unlock editing with the new password.

```bash
sudo python3 /opt/gps-dashboard/admin_password.py
```

### Read the clock and satellite measurements

**System clock vs NTP** shows how far DietPi's system clock is ahead of or behind the NTP clock maintained by Chrony. **Last Chrony offset** is the estimate from the latest clock update, and **Typical offset (RMS)** summarises offsets over time. **Source uncertainty (root distance)** combines half the root delay with root dispersion. **Clock drift correction** shows the estimated frequency error in parts per million, with the estimated uncertainty. [Chrony tracking reference](https://chrony-project.org/doc/4.6/chronyc.html#tracking)

**Server time − GPS at receipt** compares the GPS timestamp with the server clock when the dashboard receives the report from gpsd. A positive result means the server timestamp was ahead of the reported GPS timestamp. The comparison includes serial and processing delay. **GPS timestamp error (reported)** shows the receiver's estimate when gpsd supplies it. [GPSD report reference](https://gpsd.gitlab.io/gpsd/gpsd_json.html)

The satellite table distinguishes satellites used in the current fix from other visible satellites. It shows PRN, signal strength, azimuth measured clockwise from true north, elevation above the horizon, and reported health. The sky map displays HDOP (horizontal), PDOP (position) and TDOP (time) when available. A dash means the receiver or Chrony did not provide a usable value. [GPSD satellite fields](https://gpsd.gitlab.io/gpsd/gpsd_json.html#_sky)

## 8. Measure the GPS offset morning and evening

The timer records a measurement at **08:00 and 20:00 Denmark time**. It compares active GPS measurements with at least three usable external NTP sources and records the median difference and the spread between those sources in milliseconds. The original setup measured a difference of about **60 ms**. Use your own measurements to assess the offset on your device.

```bash
systemctl start gps-ntp-measurement.service
systemctl list-timers --all gps-ntp-measurement.timer
tail -n 5 /var/lib/gps-ntp-measurement/history.jsonl
```

`measured` means the service saved a comparison. `gps_not_selected` means an external source was active. `too_few_peers` means there were too few external measurements for a meaningful comparison. The timer records results locally for manual review.

## Command reference

| Command | What it does |
| --- | --- |
| `ssh root@192.168.1.50` | Opens a remote administrative shell on DietPi. |
| `timedatectl status` | Shows the system time zone and time synchronisation status. |
| `systemctl disable --now systemd-timesyncd.service` | Stops the previous time service and disables automatic start if the service is still active. |
| `ip -4 -br addr` and `ip -4 route` | Show IPv4 addresses and routes. |
| `lsusb` and `ls -l` | Identify the USB receiver and show the serial device or its symbolic link. |
| `dmesg`, `grep -Ei` and `tail -20` | Read kernel messages, filter them for the listed GPS and USB terms and show the last 20 matches. |
| `apt-get update` and `apt-get install` | Refresh package lists and install the selected Debian packages. `--no-install-recommends` skips packages marked as recommendations. |
| `dpkg-query -W chrony gpsd` | Shows the installed package versions. |
| `mkdir -p` and `cd` | Create the project directory and change to it. |
| `tar -czf -` and `tar -xzf -` | Write a compressed archive to standard output and extract it from standard input on the other end. The pipe sends the archive through SSH. |
| `python3 install.py --help` and `python3 install.py` | Show installer options or write the configuration, install the project and validate its services. |
| `sudo python3 /opt/gps-dashboard/admin_password.py` | Prompts for a new dashboard password and restarts the dashboard to apply it. |
| `dpkg --compare-versions` | Compares installed package versions with the installer's minimum requirements. |
| `chronyd -p -f /etc/chrony/chrony.conf` | Prints the parsed configuration for validation without starting a time service. |
| `systemd-analyze verify` and `systemctl daemon-reload` | Check the unit files and tell systemd to reload its unit definitions. |
| `systemctl enable`, `start` and `restart` | Configure automatic start, start a service now or restart it with the new settings. |
| `systemctl is-active` and `journalctl -u` | Show service status and journal messages for a specific unit. |
| `chronyc sources -v` and `chronyc tracking` | Show available sources and the reference Chrony currently uses. The `-n` option disables DNS lookups. |
| `chronyc sourcestats` and `chronyc selectdata` | Show source offsets and variability and explain how Chrony evaluates sources. |
| `chronyc reload sources`, `selectopts` and `reselect` | Reload external sources, update selection options for the GPS source and trigger source selection. |
| `chronyc accheck 192.168.1.20` | Checks whether Chrony's access rules allow that client address. |
| `ss -lun` and `ss -ltn` | List listening UDP and TCP ports, such as 123 and 80. |
| `curl -fsS` | Fetches a web page or JSON response. `-f` treats HTTP errors as command failures. `-sS` hides progress and shows errors. |
| `python3 ntp-probe.py 192.168.1.50` | Tests the server's UDP 123 response without setting the client's clock. |
| `systemctl list-timers` and `tail` | Show the next scheduled measurement and the most recent saved results. |

## Troubleshooting

- **The system detects the USB device, but GPS data is missing.** Check the device name, USB data cable and antenna placement. Run `journalctl -b -u gpsd.service -u chrony.service -n 40 --no-pager`. Check that `/run/chrony.clk.ttyACM0.sock` matches the selected serial device. If you change devices, rerun the installer with the new `--gps-device`.
- **Chrony stays on external NTP.** Run `chronyc -n sources -v`, `chronyc selectdata` and `journalctl -b -u chrony.service -n 40 --no-pager`. Check GPS fix and source preference. A question mark can appear while Chrony is collecting samples or if it considers the source unsuitable.
- **The dashboard opens, but the editing controls are missing.** Use the exact address `http://SERVER_IP/` and select **Unlock editing** under **NTP backup**. If you forgot the dashboard password, reset it from a DietPi terminal.
- **NTP requests from another VLAN go unanswered.** Check routing and firewall access for UDP 123. On DietPi, run `chronyc accheck CLIENT_IP` with the actual client address. Run `ntp-probe.py` from the affected VLAN.
- **Port 80 is already in use.** Run `ss -ltnp 'sport = :80'` to identify the process. The installer stops if another web service owns the port.
- **You need higher precision than serial GPS can provide.** The original setup received serial GPS timestamps. The system exposed `/dev/pps0`, but it recorded no pulses on this USB connection. Verify that the system receives actual pulses before configuring PPS. [Chrony guidance on PPS and offset](https://chrony-project.org/faq.html)

## Calibrate USB GPS timing

The USB GPS messages can arrive with a repeatable delay. Compare the GPS source with several usable external NTP sources using `chronyc sources -v` and `chronyc sourcestats -v`. Use a consistent difference across fresh samples to choose an `offset` in seconds. Follow [Chrony's GPS guidance](https://chrony-project.org/faq) for the sign and comparison method.

On Chrony versions that support it, `sudo chronyc offset GPS <seconds>` applies a live correction. Let the clock settle and compare it with the same external sources again. After verification, add `offset <seconds>` to the GPS `refclock` line in `/etc/chrony/conf.d/gps-lan.conf` and run `sudo chronyd -p` to validate the configuration. The installer preserves an existing offset when it keeps the same GPS socket. The correction is specific to the receiver and its connection. A usable [hardware PPS signal](https://www.gpsd.io/gpsd-time-service-howto.html) can provide more precise time.

## Files for GitHub

Upload the contents of the extracted project folder to your repository. GitHub uses `README.md` as the project landing page. Open `Guide.html` for the standalone browser version. The dashboard that runs on DietPi is in `src/index.html`.

| File or directory | Purpose |
| --- | --- |
| `README.md`, `Guide.html` | Installation guide in Markdown and HTML |
| `install.py` | DietPi installation and validation |
| `ntp-probe.py` | NTP client test from another device with Python 3 |
| `PTP.md`, `ptp.py`, `gps-ptp.service` | Optional wired Ethernet PTPv2 setup and verification |
| `src/` | Dashboard, NTP source management and GPS offset measurement |
| `systemd/` | Services, local administration socket and timer |

The installation package uses example addresses. Keep your filled-in Wi‑Fi and SSH configurations out of the repository.
