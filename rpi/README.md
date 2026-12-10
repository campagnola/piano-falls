# Raspberry Pi LED-matrix display

A strip of eight 64×64 LED panels sits right behind the keys, giving a 512×64-pixel
display about as wide as the keyboard. A Raspberry Pi 4 drives the panels through an
Adafruit RGB Matrix Bonnet. The Pi does no rendering of its own. Piano Falls runs on the
host PC, draws every frame (`pianofalls/rpi_display.py`), and streams raw RGB frames to
the Pi over a direct Ethernet cable.

```
host PC (pianofalls.py)                      Raspberry Pi 4 ("raspiano")
  RPiRenderer ──► FrameSender ── TCP:1337 ──►  net_stream ──stdin──► ledcat ──► Bonnet ──► 8 panels
  10.10.10.2      512×64×3 bytes per frame      10.10.10.10            (rpi-rgb-led-matrix)
```

## Files in this folder

| File | Goes to (on the Pi) | Purpose |
|---|---|---|
| `start_piano_server.sh` | `~/start_piano_server.sh` | Starts the display server with the panel settings |
| `net_stream` | `~/matrix/rpi-rgb-led-matrix/examples-api-use/` | Listens on TCP/UDP and pipes the frames into `ledcat` |
| `ledcat.cc` | `~/matrix/rpi-rgb-led-matrix/examples-api-use/` (replaces upstream's) | Reads RGB24 frames from stdin and draws them on the panels. Defaults are changed to `adafruit-hat-pwm` and 64×64 |
| `rpi-rgb-led-matrix.patch` | applied to the library checkout | Allows `--led-slowdown-gpio=6` (upstream stops at 5) |
| `hardware/bracket_model.blend` | — | Blender model of the bracket |

## Hardware

### Parts

| Qty | Part | Adafruit ID |
|---|---|---|
| 1 | Raspberry Pi 4 Model B, 2 GB | [4292](https://www.adafruit.com/product/4292) |
| 1 | RGB Matrix Bonnet for Raspberry Pi | [3211](https://www.adafruit.com/product/3211) |
| 8 | 64×64 RGB LED Matrix Panel, 2.5 mm pitch, 45° curb-cut | [5407](https://www.adafruit.com/product/5407) |
| 1 | 5V 10A switching power supply | [658](https://www.adafruit.com/product/658) |

You also need a microSD card, a USB-C supply for the Pi, and an Ethernet cable from the Pi
to the host PC. The host needs a free Ethernet port; it uses Wi-Fi for everything else.

The 5407 panels are 160×160 mm each, so the eight together are 1280 mm wide. A
piano keyboard is about 1225 mm wide. The renderer draws the 88 keys between pixel
columns 10 and 501 (`bounds` in the config below), which is 491 px × 2.5 mm ≈ 1228 mm.

The panels use 1/32 scan with five address lines (A–E).

### Bonnet soldering

The config needs **two** solder modifications on the Bonnet.

1. **E address line: required for any 64-row panel.** The Bonnet's E solder jumper has a
   middle pad that can be bridged to either "8" or "16". Melt a blob of solder to short
   the middle pad to **8**, which is what Adafruit-store 64×64 panels use. This connects
   the panel's E line to GPIO 24. Without it, the panel shows the same 32-row image twice.
2. **Quality mod (GPIO4 ↔ GPIO18): required for `--led-gpio-mapping=adafruit-hat-pwm`.**
   Solder a short jumper wire between the GPIO4 and GPIO18 pads on the Bonnet. This
   drives the panels' output-enable from the Pi's hardware PWM. That gives much steadier
   timing and less flicker than software timing. The catch is that the Pi's built-in
   audio has to stay disabled (see software setup). Without this jumper, the
   `adafruit-hat-pwm` mapping will not light the panels properly.

See Adafruit's [Bonnet guide](https://learn.adafruit.com/adafruit-rgb-matrix-bonnet-for-raspberry-pi)
("Matrix Setup" and "Pinouts" pages) for photos of the pad locations.

### Panel chain

- Seat the Bonnet on the Pi's GPIO header.
- Run the ribbon cable from the Bonnet's output to the **input** of panel 1. Each panel's
  output feeds the next panel's input. The arrows printed on the back of the panels
  should all point the same way along the chain.
- Panel 1, the one nearest the Pi in the chain, is pixel columns 0–63. The renderer puts
  the lowest key at the left of the frame and the play line at the bottom (row 63). So
  panel 1 goes at the **bass end**, with all panels mounted upright, and the falling notes
  move toward the keys.

### Power

- The 5V 10A supply plugs into the Bonnet's DC jack. Each panel's power cable (4-pin
  connector at the panel, spade lugs at the other end) connects red to +5V and black to
  GND.
- Power the Pi from its own USB-C supply. The Bonnet has a diode that can back-feed the
  Pi, but Adafruit recommends separate power.
- Adafruit rates each 5407 panel at up to 4 A at full white, which is far more than 10 A
  for eight panels. 10 A is enough here because the waterfall is mostly black, and the
  server runs at `--led-brightness=70`. Don't run full-screen white test patterns on
  this supply.

## Software setup on the Pi

The current Pi (`raspiano`) runs Raspberry Pi OS based on Debian 12 "bookworm", 64-bit.

### 1. Base OS

1. Flash Raspberry Pi OS (64-bit) with Raspberry Pi Imager. Lite is enough; no desktop is
   needed. In the Imager settings, set the hostname (`raspiano`) and user, enable SSH,
   and enter your Wi-Fi details. Wi-Fi gives the Pi internet access and a way in.
2. In `sudo raspi-config` → Interface Options, disable VNC if it is enabled.
3. Install the build tools:
   ```bash
   sudo apt update
   sudo apt install -y git build-essential python-is-python3 ethtool
   ```
4. If you installed the desktop image, remove it and stop the display manager:
   ```bash
   sudo apt remove wayfire wf-panel-pi && sudo apt autoremove
   sudo systemctl disable --now lightdm
   ```

### 2. Reduce timing jitter

The panels are refreshed by bit-banging GPIO from user space. Anything else that runs on
the Pi causes visible flicker.

```bash
# Built-in audio shares the PWM hardware with the quality mod: it must be disabled
echo "blacklist snd_bcm2835" | sudo tee /etc/modprobe.d/blacklist-rgb-matrix.conf

# Background timers and services that cause periodic glitches
sudo systemctl disable --now man-db.timer apt-daily.timer dpkg-db-backup.timer apt-daily-upgrade.timer
sudo systemctl disable --now avahi-daemon packagekit cups-browsed cups triggerhappy
```

Reserve CPU core 3 for the matrix refresh thread: add ` isolcpus=3` to the end of the
single line in `/boot/firmware/cmdline.txt`. It must be separated by a **space**, not a
comma. Reboot afterwards. To check it worked, run `cat /sys/devices/system/cpu/isolated`;
it should print `3`.

### 3. Network: direct link to the host

The Pi and host share a dedicated Ethernet cable with static addresses. The Pi's
internet traffic stays on Wi-Fi.

On the Pi (`eth0` → 10.10.10.10):
```bash
sudo nmcli con mod "Wired connection 1" ipv4.method manual ipv4.addresses 10.10.10.10/24 ipv6.method disabled
sudo nmcli con up "Wired connection 1"
```

On the host (replace `enp3s0` with its Ethernet interface):
```bash
sudo nmcli con add type ethernet ifname enp3s0 con-name raspiano ipv4.method manual ipv4.addresses 10.10.10.2/24 ipv6.method disabled
```

The Pi's Ethernet adapter has broken Energy-Efficient-Ethernet power management, which
causes packet loss and stuttering frames. Turn EEE off at every boot by adding this line
to `/etc/rc.local`, before `exit 0`:
```bash
ethtool --set-eee eth0 eee off
```
`/etc/rc.local` must be executable (`sudo chmod +x /etc/rc.local`). To check it, run
`sudo ethtool --show-eee eth0`, which should report `EEE status: disabled`.

### 4. Build the matrix driver

The display uses [hzeller/rpi-rgb-led-matrix](https://github.com/hzeller/rpi-rgb-led-matrix)
at commit `a3eea99`, the commit pinned by Adafruit's Bonnet installer, plus the files
in this folder. Copy this `rpi/` folder to the Pi first (for example with
`scp -r rpi raspiano:`), then:

```bash
mkdir -p ~/matrix && cd ~/matrix
git clone https://github.com/hzeller/rpi-rgb-led-matrix
cd rpi-rgb-led-matrix
git checkout a3eea997a9254b83ab2de97ae80d83588f696387
git apply ~/rpi/rpi-rgb-led-matrix.patch
cp ~/rpi/ledcat.cc ~/rpi/net_stream examples-api-use/
make -C examples-api-use ledcat        # also builds lib/librgbmatrix
cp ~/rpi/start_piano_server.sh ~/
```

`net_stream` uses only the Python standard library.

### 5. Test the panels

Before involving the network, check the wiring and the Bonnet jumpers with the library's
demo:
```bash
cd ~/matrix/rpi-rgb-led-matrix/examples-api-use
make demo
sudo ./demo -D0 --led-gpio-mapping=adafruit-hat-pwm --led-rows=64 --led-cols=64 --led-chain=8 --led-slowdown-gpio=6 --led-brightness=30
```
You should see a rotating square spanning all 8 panels. If the top and bottom halves of
each panel show the same thing, the E jumper is missing. If nothing lights up, check the
GPIO4–GPIO18 jumper.

## Running the display

1. On the Pi, start the server. It does not start at boot. Log in with `ssh raspiano`,
   then run:
   ```bash
   ~/start_piano_server.sh
   ```
   This runs `net_stream` on TCP port 1337 in the background. `net_stream` starts
   `ledcat` with the panel options below and feeds it each frame it receives.
2. On the host, enable the display in `~/.pianofalls/config.json`:
   ```json
   "rpi_display": {"ip_address": "10.10.10.10", "port": 1337, "udp": false,
                   "resolution": [64, 512], "bounds": [10, 501]}
   ```
   `resolution` is `[rows, columns]`. `bounds` are the first and last pixel columns that
   the 88 keys are drawn across; adjust them to line the notes up with the physical keys.
3. Start Piano Falls (`python pianofalls.py`). It connects to the Pi only once, at
   startup, so start the server first (see Troubleshooting if you didn't). When Piano
   Falls exits, it sends a blank frame to clear the panels.

### Server options

`start_piano_server.sh` passes these to `ledcat`:

| Option | Why |
|---|---|
| `--led-gpio-mapping=adafruit-hat-pwm` | Bonnet pinout using hardware PWM (needs the GPIO4–GPIO18 jumper) |
| `--led-rows=64 --led-cols=64 --led-chain=8` | Eight 64×64 panels in one chain → 512×64 |
| `--led-slowdown-gpio=6` | The Pi 4 drives GPIO faster than these panels can follow; 6 needs the library patch |
| `--led-pwm-bits=10 --led-pwm-dither-bits=0` | Fewer color bits than the default 11, for a higher refresh rate |
| `--led-brightness=70` | Keeps the current draw well within the 10 A supply |
| `--led-show-refresh` | Prints the refresh rate (discarded, since the script sends output to `/dev/null`) |

To stop the server: `ssh raspiano sudo pkill -f net_stream`.

## Troubleshooting

- **Stuttering or frozen frames:** check that EEE is off on `eth0` (see step 3).
- **Flicker or sparkles:** make sure audio is blacklisted, the timers and services are
  disabled, and `isolcpus=3` is actually active. Raising `--led-slowdown-gpio` or lowering
  `--led-pwm-bits` can also help.
- **`ConnectionRefusedError` at startup, panels dark:** the server isn't running, or the
  Ethernet link is down. The app keeps running but never reconnects. Check with
  `ping 10.10.10.10` from the host, then start the server and restart Piano Falls.
- **Server exits right away, or panels stay dark with no error:** `start_piano_server.sh`
  sends the server's output to `/dev/null`, which hides errors such as a rejected
  `--led-*` flag or a failed GPIO setup. To see them, SSH in, `cd` to
  `~/matrix/rpi-rgb-led-matrix/examples-api-use`, and run the `sudo python net_stream ...`
  line from `start_piano_server.sh` in the foreground, without the trailing
  `> /dev/null &`.
