# Winston's Pi 5: what it can carry, and the camera design

Written 25 December 2026 from a review of the Pi side against the hardware. The Pi runs Debian 13 with Python 3.13
(not Raspberry Pi OS Bookworm; the touch code uses libgpiod 2, so do not reimage to Bookworm).

## Load

Everything planned fits in about two thirds of one of the four cores: camera capture and decode, YuNet on a 320x240
downscale every frame, SFace twice a second, a JPEG stream for the page at 10 fps, a wake word, the microphones,
tailscaled and Bluetooth. Each service is its own process, so Python's GIL does not matter. Memory is about 400 MB.
Give the face process `cv2.setNumThreads(2)` and `Nice=10`; the touch and voice units `Nice=-5`.

## One owner for the camera

Today three things open `/dev/video0`: the arrival check, the touch pad's presence check and the preview. A live face
service would hold the camera and the touch pad's check would fail with `camera_unavailable`, which quietly stops a
tap from waking Winston. The design:

- One service, `winston-face`, owns the camera. It publishes the MJPEG preview on loopback and writes
  `/run/winston-face/state.json` (tmpfs, `RuntimeDirectory=winston-face`) about twice a second:
  `{"faces": n, "box": [x, y, w, h] as shares of the frame, "who": "craige" | null, "moving": bool, "phone": bool, "at": ts}`.
- Everything else reads that file: the touch pad's presence check, the job gate's `camera_preview_state`, the
  Welcome page's face box, the morning-briefing trigger (movement, then a face, then it's him, then he's still for a
  few seconds), and the on-silent rule.
- Enrolment and the fresh check take frames from the same service (`face-enroll` with a pose; `face-verify`), so the
  preview never cuts out between poses.
- The face profile moves from a home folder to `/opt/winston/face` (units with `ProtectHome=true` cannot see a home
  folder), read-only to the worker.
- Capture at 640x480 YUYV (cheaper than MJPG to decode), 15 fps, `CAP_PROP_BUFFERSIZE 1`; detect on a 320x240 copy.
  Realistic rates on this Pi: YuNet 320x240 35 to 50 fps, 640x480 12 to 15 fps; SFace about 25 ms per face;
  frame differencing under 5 ms.

## Movement, presence and the phone

- Movement: frame differencing (or MOG2) at 320x240. "He has sat down" = movement in the frame, then a face, then
  SFace says it is him, then little movement for a few seconds. That is the cue for the quiet morning briefing.
- Phone to the ear: a face detector cannot see a phone. A small object detector (YOLO nano in ONNX, "cell phone"
  class) at one or two frames a second, looking for a phone within a hand's width of the face box, held for a few
  seconds, says "Phone call. On silent." Clear for ten seconds brings him back. The phone app can also say it is on
  a call, and the PC already notices a call app opening the microphone; the landline is the camera's job alone.
  Measure the detector on the Pi before promising it.
- Depth: no. One webcam has no geometry to measure and monocular depth nets take seconds a frame here. Face-box
  width is a fair stand-in for distance. If room depth is ever wanted, a VL53L5CX 8x8 time-of-flight module (I2C)
  or an LD2410 mmWave sensor (UART) is the lightweight route.
- MediaPipe and tflite-runtime have no wheels for Python 3.13 on aarch64; do not plan on them.

## Power and the over-current count

5392 over-current events while the old camera module was plugged in is not a hungry camera; a device merely over
budget trips once or a few times. Thousands of trips means VBUS cycling, almost certainly the spliced lead. Before the
webcam goes in:

1. `dmesg -w | grep -i over-current` for a minute with nothing plugged in: the count must not rise.
2. `vcgencmd get_throttled` must be `0x0`, and `xxd /proc/device-tree/chosen/power/max_current` should show 5000
   (then USB gets 1.6 A; otherwise 600 mA in total; add `usb_max_current_enable=1` only if the supply truly gives 5 A).
3. Plug the webcam with its factory cable into a black USB 2 port; `lsusb -v | grep MaxPower`.

Mics and the touch pad draw a few milliamps; Bluetooth is on the board. The 27 W supply is fine.

## Audio

Capture is raw ALSA (`arecord plughw`) and playback is PipeWire (`pw-play`). WirePlumber also manages the voicehat
card, so a PipeWire client capturing makes `arecord` fail with EBUSY, and `pw-play` needs a user session
(`loginctl enable-linger winstonadmin`) when run from a system unit. Pick one: capture through `pw-record --target`
too, or add a WirePlumber rule that leaves the `googlevoicehat` device alone. Bluetooth shares the radio with 2.4 GHz
Wi-Fi; use 5 GHz or Ethernet or the speaker stutters.

## Checked and fine

- BCM17 is physical pin 11; gpiochip0 is the header on Debian 13 (`gpioinfo -c gpiochip0 | head -1` says pinctrl-rp1).
- `googlevoicehat-soundcard` at 48 kHz S32_LE 2 ch is the right INMP441 recipe; both mics measured working on 22 December.
- The worker user needs the `audio`, `video` and `gpio` groups (the installer now adds all three).
- SD wear from the gate's small JSON writes is negligible; only the face state belongs on tmpfs.
- Cooling: enclosed case, PE summer, about 0.7 of a core sustained: expect 65 to 75 °C, within the 80 °C soft limit
  but thin. Fit the official Active Cooler. No other `config.txt` lines are needed.
