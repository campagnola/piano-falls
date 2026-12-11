#!/bin/bash
# Runs the LED-matrix display server in the foreground. Needs root (GPIO access).
# piano-display@<user>.service runs this at boot. To watch its output, including the live
# refresh rate:  sudo systemctl stop piano-display@$USER && sudo ~/start_piano_server.sh
#
# These flags were tuned to get a usable refresh rate from 8 chained panels; see
# README.md ("What the refresh rate depends on") before changing them.
#   --led-gpio-mapping=adafruit-hat-pwm   Bonnet pinout with hardware-PWM pulse timing. Needs
#                                         the GPIO4-GPIO18 jumper and onboard audio disabled.
#   --led-rows=64 --led-cols=64 --led-chain=8   Eight 64x64 panels in one chain -> 512x64.
#   --led-slowdown-gpio=6                 The Pi 4 toggles GPIO faster than this chain can
#                                         follow. 6 is the lowest value that shows
#                                         test_pattern.py cleanly on all 8 panels.
#   --led-slowdown-data=7                 While clocking in pixels, these replace
#   --led-slowdown-clock=4                --led-slowdown-gpio: the slowdown after setting
#                                         each column's data, and after raising the
#                                         clock. The lowest clean values are 6 and 3;
#                                         these add one of margin. The scale changes
#                                         between library versions, so re-test after
#                                         upgrading.
#   --led-pwm-bits=10                     One bit less than the default 11: shorter refresh
#                                         cycle for slightly less color depth.
#   --led-pwm-dither-bits=0               No temporal dithering (the library default).
#   --led-brightness=70                   Keeps the current draw well within the 10 A supply.
#   --led-show-refresh                    Prints the refresh rate on every refresh; the
#                                         service discards stdout.
exec python3 "$(dirname "$0")/matrix/rpi-rgb-led-matrix/examples-api-use/net_stream" 1337 tcp \
    --led-gpio-mapping=adafruit-hat-pwm \
    --led-rows=64 --led-cols=64 --led-chain=8 \
    --led-slowdown-gpio=6 --led-slowdown-data=7 --led-slowdown-clock=4 \
    --led-pwm-bits=10 --led-pwm-dither-bits=0 \
    --led-brightness=70 \
    --led-show-refresh
