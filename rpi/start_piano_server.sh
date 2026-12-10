#!/bin/bash
cd matrix/rpi-rgb-led-matrix/examples-api-use/
sudo python net_stream 1337 tcp --led-gpio-mapping=adafruit-hat-pwm --led-rows=64 --led-cols=64 --led-chain=8 --led-slowdown-gpio=6 --led-show-refresh --led-pwm-bits=10 --led-pwm-dither-bits=0 --led-brightness=70 > /dev/null &
