@echo off
rem Switches Winston's Pi off properly, so the power can be unplugged. Nathan types the passphrase and the Pi's password.
title Shut down Winston's Pi
echo First your key's passphrase, then the Pi's password. Nothing shows while you type.
ssh -t -o HostName=100.125.115.0 -o ConnectTimeout=10 winston-admin "sudo shutdown -h now"
echo.
echo If it said the system is powering off, wait until the green light on the Pi stops blinking, then unplug it.
pause
