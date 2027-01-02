# Raspberry Pi LED-matrix display

A strip of eight 64×64 LED panels sits right behind the keys, giving a 512×64-pixel
display about as wide as the keyboard. A Raspberry Pi 4 drives the panels through an
Adafruit RGB Matrix Bonnet. The Pi does no rendering of its own. Piano Falls runs on the
host PC, draws every frame (`pianofalls/rpi_display.py`), and streams raw RGB frames to
the Pi over a direct Ethernet cable.

```
host PC (pianofalls.py)                          Raspberry Pi 4
  RPiRenderer ──► FrameSender ── frames ───────►  frame_server ──► Bonnet ──► 8 panels
  10.10.10.2                 ◄── time shown ───   10.10.10.10     (rpi-rgb-led-matrix)
                TCP:1337, 512×64×3 bytes per frame
```

`frame_server` puts each frame on the panels for exactly one refresh, then tells Piano Falls
when it did. Piano Falls uses these replies to pace its rendering to the panels' refresh rate
and to keep a frame always waiting on the Pi; see [Frame delivery](#frame-delivery).

## Files in this folder

| File | Goes to (on the Pi) | Purpose |
|---|---|---|
| `start_piano_server.sh` | `~/start_piano_server.sh` | Runs the display server with the tuned panel settings (each flag is explained in the script) |
| `piano-display@.service` | `/etc/systemd/system/` | Starts `start_piano_server.sh` at boot and restarts it if it dies |
| `frame_server.cc` | built as `~/frame_server` | The display server: receives frames over TCP and shows each for one panel refresh |
| `status_server.py` | `~/status_server.py` | Reports voltage, CPU speed and setup problems to Piano Falls |
| `piano-status@.service` | `/etc/systemd/system/` | Starts `status_server.py` at boot |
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
- a microSD card for the Pi
- solder and heat-shrink tubing to splice the panels' power cables together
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
| `hardware/piano_screen_parts.chitubox` | The parts laid out with supports, ready to slice for a resin printer (the original was printed in Elegoo tough resin) |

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
- Use the ribbon cables that come with the panels. Run one from the Bonnet's output to
  the **input** of panel 1. Each panel's output feeds the next panel's input. The arrows
  printed on the back of the panels should all point the same way along the chain.
- Panel 1, the one nearest the Pi in the chain, is pixel columns 0–63. The renderer puts
  the lowest key at the left of the frame and the play line at the bottom (row 63). So
  panel 1 goes at the **bass end**, with all panels mounted upright, and the falling notes
  move toward the keys.

### Power

- The 5V 10A supply plugs into the Bonnet's DC jack and powers everything. The Bonnet
  passes 5V on to the Pi through the GPIO header, so the Pi has no USB-C supply.
- All eight panels are wired in parallel to the Bonnet's 5V output: red to +5V and black to
  GND. The power cables that come with the panels are spliced together (soldered, with heat
  shrink).
- Because the Pi and panels share this supply, a poor contact at the plug or a splice
  lowers the Pi's voltage too, most of all when the panels are bright.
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

The display uses [hzeller/rpi-rgb-led-matrix](https://github.com/hzeller/rpi-rgb-led-matrix).
Copy this `rpi/` folder to the Pi first (for example with
`scp -r rpi <user>@<pi-hostname>:`), then build the library and the display server:

```bash
mkdir -p ~/matrix && cd ~/matrix
git clone https://github.com/hzeller/rpi-rgb-led-matrix
cd rpi-rgb-led-matrix
make -C lib
g++ -O3 -Wall -Iinclude ~/rpi/frame_server.cc -o ~/frame_server -Llib -lrgbmatrix -lrt -lm -lpthread
cp ~/rpi/start_piano_server.sh ~/
```

The flags in `start_piano_server.sh` were last tested with library commit `5bc51c3`
(2026-12-27). What a slowdown value means can change between library versions, so check for
stray pixels with the test pattern (step 6) after building or updating the library.

### 5. Start the server at boot

`piano-display@.service` is a template unit. The instance name is the user whose home
directory holds `start_piano_server.sh`, so the commands below use `$USER`.
```bash
sudo cp ~/rpi/piano-display@.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now piano-display@$USER
```

Then install the status server, which tells Piano Falls about voltage, CPU speed and setup
problems:
```bash
cp ~/rpi/status_server.py ~/
sudo cp ~/rpi/piano-status@.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now piano-status@$USER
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
   "rpi_display": {"ip_address": "10.10.10.10", "port": 1337,
                   "resolution": [64, 512], "bounds": [10, 501]}
   ```
   `resolution` is `[rows, columns]`. `bounds` are the first and last pixel columns that
   the 88 keys are drawn across; adjust them to line the notes up with the physical keys.
3. Start Piano Falls (`python pianofalls.py`). It tries to connect to the Pi every few
   seconds until it succeeds, and again whenever the connection is lost, so the two can be
   started in either order. When Piano Falls exits, it sends a blank frame to clear the
   panels.

The icon at the right of Piano Falls' control panel shows whether the display is connected
and healthy. Click it for the refresh rate, recent voltage dips, CPU state, and whether the
settings below are in place.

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

With everything in place, the panels refresh at about 72 Hz, measured with
`--led-show-refresh` while `test_pattern.py` was streaming.

**Panel refresh** (the library's refresh thread, running continuously):

| What | Where | Why |
|---|---|---|
| `adafruit-hat-pwm` mapping + GPIO4–GPIO18 jumper | `start_piano_server.sh`, Bonnet | The Pi's PWM hardware times the pulses instead of software |
| `--led-slowdown-data=7 --led-slowdown-clock=4` | `start_piano_server.sh` | The Pi 4 toggles GPIO faster than this chain can follow. Clocking in pixel data takes most of each refresh. Each column needs time after its data is set (at least 6) and after the clock rises (at least 3); these values add one of margin to each. Tuning the two separately gave ~68 Hz when first tuned, against ~54 Hz with `--led-slowdown-gpio=6` alone |
| `--led-pwm-bits=10` and the other `--led-*` flags | `start_piano_server.sh` | Each flag is explained in the script |
| Built-in audio blacklisted | `/etc/modprobe.d/blacklist-rgb-matrix.conf` | The sound driver uses the same PWM hardware as the pwm mapping |
| `isolcpus=3` | `/boot/firmware/cmdline.txt` | The library pins its refresh thread to core 3; this keeps everything else off that core |
| Background timers and services disabled | setup step 2 | They cause periodic glitches |

### Frame delivery

For smooth motion, every panel refresh should show a new frame, and each frame should be
drawn for the moment it appears. A frame that misses its refresh leaves the previous one
on the panels twice (a stutter), and frames that arrive faster than the refresh pile up or
get dropped. So the panels' refresh paces the whole pipeline:

1. `frame_server` copies each received frame into an off-screen buffer and swaps it in when
   the refresh in progress ends (`SwapOnVSync`). It then replies with the time of the swap
   (8 bytes: int64 nanoseconds, the Pi's `CLOCK_MONOTONIC`) and reads the next frame.
2. Piano Falls (`FrameSender` in `pianofalls/rpi_display.py`) keeps at most
   `FrameSender.max_queued` = 2 frames sent but not yet shown. Each reply frees a slot,
   and the next frame is rendered at once, so one frame always waits on the Pi while the
   next is on its way. That leaves about two refresh periods to render and send each
   frame.
3. From the replies it measures the refresh period and the offset between the two clocks,
   and predicts when the next frame will be shown. It draws the song as it was
   `max_queued` refreshes before that moment (`TimeScroller.time_at()`), so consecutive
   frames advance by exactly one refresh period of song time. The panels show the song
   about 30 ms late.

Measured with the Moonlight Sonata 3rd movement in tempo mode for 3 minutes: 11,700
frames at 65.2 Hz, each shown for exactly one refresh, and each advancing the song by
15.33 ms ± 0.02 ms. Rendering a frame takes 0.7 ms (median), 4 ms (99th percentile).

| What | Where | Why |
|---|---|---|
| Frames paced by the replies, as above | `pianofalls/rpi_display.py`, `frame_server.cc` | One new frame per refresh, none dropped or repeated |
| Double buffering with `SwapOnVSync` | `frame_server.cc` | A frame never changes while the panels are drawing it (no tearing) |
| Render only when something changed, plus two frames once a second | `pianofalls/rpi_display.py` | Almost no work when idle; the extra frames detect a lost connection and measure the refresh rate |
| `TCP_NODELAY` at both ends | `pianofalls/rpi_display.py`, `frame_server.cc` | The end of a frame, and each reply, go out at once instead of waiting for acknowledgements |
| Direct Ethernet link, TCP | setup step 3 | Low and predictable latency |
| EEE off on `eth0` | `/etc/rc.local` | The adapter's power saving drops packets, and TCP stalls to resend them |

`--led-pwm-lsb-nanoseconds` is left at its default of 130 ns. Shorter times raise the
refresh rate but can cause ghosting. Other settings that were tested and not used:
`--led-slowdown-gpio` 0–5 on its own, data slowdown 3–5, clock slowdown 1–2, 8 and 11
PWM bits, and an LSB time of 50 ns.

## Troubleshooting

- **Stuttering or frozen frames:** check that EEE is off on `eth0` (see step 3).
- **Whole panels flicker, refresh rate around 30 Hz:** the Pi is probably short of power and
  has slowed its CPU. Run `vcgencmd get_throttled`: `0x0` is good, and a last digit other
  than 0 means there is a problem right now. Check the 5V supply, its plug in the Bonnet's
  jack, and the power splices. Wiggling a bad connection makes the voltage come and go.
- **Flicker or sparkles:** check everything under
  [What the refresh rate depends on](#what-the-refresh-rate-depends-on), especially that
  `isolcpus=3` is actually active.
- **`RPi display unavailable` printed by Piano Falls, panels dark:** the server isn't
  running, or the Ethernet link is down. Check with `ping 10.10.10.10` from the host and
  `systemctl status piano-display@$USER` on the Pi. Piano Falls reconnects on its own once
  the server is reachable.
- **Panels stay dark, or `systemctl status piano-display@$USER` shows it restarting or
  `failed`:** if the server crashes repeatedly, systemd stops retrying and marks it
  failed. Run `journalctl -u piano-display@$USER -b` to see the errors, such as a
  rejected `--led-*` flag or a failed GPIO setup.
