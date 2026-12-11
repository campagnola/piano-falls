# Raspberry Pi LED-matrix display

A strip of eight 64×64 LED panels sits right behind the keys, giving a 512×64-pixel
display about as wide as the keyboard. A Raspberry Pi 4 drives the panels through an
Adafruit RGB Matrix Bonnet. The Pi does no rendering of its own. Piano Falls runs on the
host PC, draws every frame (`pianofalls/rpi_display.py`), and streams raw RGB frames to
the Pi over a direct Ethernet cable.

```
host PC (pianofalls.py)                      Raspberry Pi 4
  RPiRenderer ──► FrameSender ── TCP:1337 ──►  net_stream ──stdin──► ledcat ──► Bonnet ──► 8 panels
  10.10.10.2      512×64×3 bytes per frame      10.10.10.10            (rpi-rgb-led-matrix)
```

## Files in this folder

| File | Goes to (on the Pi) | Purpose |
|---|---|---|
| `start_piano_server.sh` | `~/start_piano_server.sh` | Runs the display server with the tuned panel settings (each flag is explained in the script) |
| `piano-display@.service` | `/etc/systemd/system/` | Starts `start_piano_server.sh` at boot and restarts it if it dies |
| `net_stream` | `~/matrix/rpi-rgb-led-matrix/examples-api-use/` | Listens on TCP/UDP and pipes the frames into `ledcat` |
| `test_pattern.py` | anywhere | Streams a test pattern covering all 8 panels to the display server |
| `hardware/` | — | 3D-printable frame: Blender model, STL exports, ChiTuBox print file, render |

## Hardware

### Parts

| Qty | Part | Adafruit ID |
|---|---|---|
| 1 | Raspberry Pi 4 Model B, 2 GB | [4292](https://www.adafruit.com/product/4292) |
| 1 | RGB Matrix Bonnet for Raspberry Pi | [3211](https://www.adafruit.com/product/3211) |
| 8 | 64×64 RGB LED Matrix Panel, 2.5 mm pitch, 45° curb-cut | [5407](https://www.adafruit.com/product/5407) |
| 1 | 5V 10A switching power supply | [658](https://www.adafruit.com/product/658) |

You also need:
- a microSD card and a USB-C supply for the Pi
- an Ethernet cable from the Pi to the host PC (the host needs a free Ethernet port and
  uses Wi-Fi for everything else)
- the frame parts listed under [Frame](#frame-3d-printed): printed parts, 56 M3 screws,
  and an aluminum extrusion rail

The 5407 panels are 160×160 mm each, so the eight together are 1280 mm wide. A
piano keyboard is about 1225 mm wide. The renderer draws the 88 keys between pixel
columns 10 and 501 (`bounds` in the config below), which is 491 px × 2.5 mm ≈ 1228 mm.

The panels use 1/32 scan with five address lines (A–E).

### Frame (3D-printed)

![Panel strip on its frame, sitting on the back of an FP-5](hardware/assembly.png)

The printed parts do three jobs. They bolt the panels together into one rigid strip,
which takes 56 M3 screws. They clamp the strip to an aluminum extrusion rail behind the
panels. And they hold the strip upright on top of the keyboard.

| File | Contents |
|---|---|
| `hardware/bracket_model.blend` | The whole assembly in Blender: panels, connectors, rail, legs, the Pi, and a stand-in for the FP-5 keyboard |
| `hardware/top_bracket.stl` | Top connector between neighbouring panels. It has a slot that holds the rail |
| `hardware/bottom_bracket.stl` | Bottom connector between neighbouring panels |
| `hardware/leg.stl` | Leg that rests on the keyboard |
| `hardware/piano_screen_parts.chitubox` | The parts laid out with supports, ready to slice for a resin printer |

- **Rail:** in the model it is about 1250 mm long with a 30 × 12 mm profile. No source
  has been found for it yet. Check the slot in `top_bracket.stl` against any profile you
  find before ordering.
- **Legs:** shaped to sit on a Roland FP-5. Other keyboards will need the legs changed in
  the Blender model.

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

Tested on Raspberry Pi OS (64-bit) based on Debian 12 "bookworm".

### 1. Base OS

1. Flash Raspberry Pi OS (64-bit) with Raspberry Pi Imager. Lite is enough; no desktop is
   needed. In the Imager settings, set a hostname and user, enable SSH, and enter your
   Wi-Fi details. Wi-Fi gives the Pi internet access and a way in.
2. In `sudo raspi-config` → Interface Options, disable VNC if it is enabled.
3. Install the build tools:
   ```bash
   sudo apt update
   sudo apt install -y git build-essential ethtool
   ```
4. If you installed the desktop image, remove it and stop the display manager:
   ```bash
   sudo apt remove wayfire wf-panel-pi && sudo apt autoremove
   sudo systemctl disable --now lightdm
   ```

### 2. Reduce timing jitter

```bash
# Built-in audio shares the PWM hardware with the quality mod: it must be disabled
echo "blacklist snd_bcm2835" | sudo tee /etc/modprobe.d/blacklist-rgb-matrix.conf

# Background timers and services that cause periodic glitches
sudo systemctl disable --now man-db.timer apt-daily.timer dpkg-db-backup.timer apt-daily-upgrade.timer
sudo systemctl disable --now avahi-daemon packagekit cups-browsed cups triggerhappy
```

To reserve CPU core 3 for the matrix refresh thread, add ` isolcpus=3` to the end of the
single line in `/boot/firmware/cmdline.txt`. It must be separated by a **space**, not a
comma. The result should look like this, all on one line. Your `PARTUUID` will differ,
and the `regdom` country code is the Wi-Fi country set in Imager:
```
console=serial0,115200 console=tty1 root=PARTUUID=xxxxxxxx-02 rootfstype=ext4 fsck.repair=yes rootwait cfg80211.ieee80211_regdom=US isolcpus=3
```
Reboot afterwards. To check it worked, run `cat /sys/devices/system/cpu/isolated`;
it should print `3`.

### 3. Network: direct link to the host

The Pi and host share a dedicated Ethernet cable with static addresses. The Pi's
internet traffic stays on Wi-Fi.

On the Pi (`eth0` → 10.10.10.10):
```bash
sudo nmcli con mod "Wired connection 1" ipv4.method manual ipv4.addresses 10.10.10.10/24 ipv6.method disabled
sudo nmcli con up "Wired connection 1"
```

On the host (replace `<interface>` with its Ethernet interface, e.g. `eth0`):
```bash
sudo nmcli con add type ethernet ifname <interface> con-name piano-pi ipv4.method manual ipv4.addresses 10.10.10.2/24 ipv6.method disabled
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
with one added commit, on the `split-slowdown` branch of
[campagnola/rpi-rgb-led-matrix](https://github.com/campagnola/rpi-rgb-led-matrix/tree/split-slowdown).
That commit adds the `--led-slowdown-data` and `--led-slowdown-clock` flags (see
[What the refresh rate depends on](#what-the-refresh-rate-depends-on)); use it until those
flags are available upstream
([hzeller/rpi-rgb-led-matrix#1922](https://github.com/hzeller/rpi-rgb-led-matrix/pull/1922)).
Its `ledcat` example draws the frames. Copy this `rpi/` folder to the Pi
first (for example with `scp -r rpi <user>@<pi-hostname>:`), then:

```bash
mkdir -p ~/matrix && cd ~/matrix
git clone -b split-slowdown https://github.com/campagnola/rpi-rgb-led-matrix
cd rpi-rgb-led-matrix
git checkout 9224fd53f720008d87aeb34905069d2403655a6d
cp ~/rpi/net_stream examples-api-use/
make -C examples-api-use ledcat        # also builds lib/librgbmatrix
cp ~/rpi/start_piano_server.sh ~/
```

`net_stream` uses only the Python standard library. If you use a different library
version, re-check the slowdown flags with the test pattern (step 6): what a given value
means changes between versions.

### 5. Start the server at boot

`piano-display@.service` is a template unit. The instance name is the user whose home
directory holds `start_piano_server.sh`, so the commands below use `$USER`.
```bash
sudo cp ~/rpi/piano-display@.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now piano-display@$USER
```

### 6. Test the panels

With the server running, stream a test pattern to it:
```bash
python3 ~/rpi/test_pattern.py      # Ctrl-C to stop
```
Each panel should show a border in its own color, with 1–8 dots in its top-left corner
(1 at the bass end). Across the whole strip there should be a rainbow band, a fine
checkerboard band, and a white line sweeping from end to end.
- **Top and bottom halves of each panel show the same thing:** the E jumper is missing.
- **Nothing lights up:** check the GPIO4–GPIO18 jumper.
- **Panels out of order:** check the ribbon-cable chain.
- **Stray or sparkling pixels, mostly in the checkerboard:** the GPIO timing is too
  fast; raise `--led-slowdown-data` and `--led-slowdown-clock` in
  `start_piano_server.sh`.

## Running the display

1. The Pi starts the display server at boot. It listens on TCP port 1337 and comes back
   up on its own if it crashes.
2. On the host, enable the display in `~/.pianofalls/config.json`:
   ```json
   "rpi_display": {"ip_address": "10.10.10.10", "port": 1337, "udp": false,
                   "resolution": [64, 512], "bounds": [10, 501]}
   ```
   `resolution` is `[rows, columns]`. `bounds` are the first and last pixel columns that
   the 88 keys are drawn across; adjust them to line the notes up with the physical keys.
3. Start Piano Falls (`python pianofalls.py`). It connects to the Pi only once, at
   startup, so the Pi must already be up (see Troubleshooting if it wasn't). When Piano
   Falls exits, it sends a blank frame to clear the panels.

Managing the server on the Pi:
```bash
systemctl status piano-display@$USER        # is it running?
journalctl -u piano-display@$USER -b        # errors since boot
sudo systemctl restart piano-display@$USER  # e.g. after changing start_piano_server.sh

# Run it in the foreground to see all output, including the live refresh rate:
sudo systemctl stop piano-display@$USER && sudo ~/start_piano_server.sh
```

## What the refresh rate depends on

Eight chained 64×64 panels push the Pi and the library close to their limits. Getting a
usable refresh rate and smooth animation took all of the settings below. If one of them
is missing, the symptom is usually visible flicker, a low refresh rate, or stutter.

With everything in place, the panels refresh at about 68 Hz, measured with
`--led-show-refresh` while `test_pattern.py` was streaming.

**Panel refresh** (the library's refresh thread, running continuously):

| What | Where | Why |
|---|---|---|
| `adafruit-hat-pwm` mapping + GPIO4–GPIO18 jumper | `start_piano_server.sh`, Bonnet | The Pi's PWM hardware times the pulses instead of software |
| `--led-slowdown-data=7 --led-slowdown-clock=4` | `start_piano_server.sh` | The Pi 4 toggles GPIO faster than this chain can follow. Clocking in pixel data takes most of each refresh. Each column needs time after its data is set (at least 6) and after the clock rises (at least 3); these values add one of margin to each. Tuning the two separately gives ~68 Hz, against ~54 Hz with `--led-slowdown-gpio=6` alone |
| `--led-pwm-bits=10` and the other `--led-*` flags | `start_piano_server.sh` | Each flag is explained in the script |
| Built-in audio blacklisted | `/etc/modprobe.d/blacklist-rgb-matrix.conf` | The sound driver uses the same PWM hardware as the pwm mapping |
| `isolcpus=3` | `/boot/firmware/cmdline.txt` | The library pins its refresh thread to core 3; this keeps everything else off that core |
| Background timers and services disabled | setup step 2 | They cause periodic glitches |

**Frame delivery** (new images from the host, at most 60 per second):

| What | Where | Why |
|---|---|---|
| Render only when something changed, send only the newest frame | `pianofalls/rpi_display.py` | No work when idle, and slow sends never build up a backlog |
| Direct Ethernet link, TCP | setup step 3 | Low and predictable latency |
| EEE off on `eth0` | `/etc/rc.local` | The adapter's power saving drops packets, and TCP stalls to resend them |
| Flush after every write, queue of at most 2 chunks | `net_stream` | Frames reach `ledcat` right away, and a slow display can't build up latency |
| 60 frames/s cap | upstream `ledcat` | Limits how often the image changes; the panel refresh itself is not affected |

`--led-pwm-lsb-nanoseconds` is left at its default of 130 ns. Shorter times raise the
refresh rate but can cause ghosting. Other settings that were tested and not used:
`--led-slowdown-gpio` 0–5 on its own, data slowdown 3–5, clock slowdown 1–2, 8 and 11
PWM bits, and an LSB time of 50 ns.

## Troubleshooting

- **Stuttering or frozen frames:** check that EEE is off on `eth0` (see step 3).
- **Flicker or sparkles:** check everything under
  [What the refresh rate depends on](#what-the-refresh-rate-depends-on), especially that
  `isolcpus=3` is actually active.
- **`ConnectionRefusedError` at startup, panels dark:** the server isn't running, or the
  Ethernet link is down. The app keeps running but never reconnects. Check with
  `ping 10.10.10.10` from the host and `systemctl status piano-display@$USER` on the Pi,
  then restart Piano Falls.
- **Panels stay dark, or `systemctl status piano-display@$USER` shows it restarting or
  `failed`:** if the server crashes repeatedly, systemd stops retrying and marks it
  failed. Run `journalctl -u piano-display@$USER -b` to see the errors, such as a
  rejected `--led-*` flag or a failed GPIO setup.
