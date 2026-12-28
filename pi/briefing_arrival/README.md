# Pi briefing camera checkpoint

## One-shot enrollment and verification

`verify.py` is the repeatable acceptance interface. It does not poll in the
background, use an AI API, start from a touch event, or retain camera frames.
It compares a short capture burst with one locally enrolled profile.

The Pi sandbox used:

```text
/home/winstonadmin/winston-acceptance-20261207/face/.venv/bin/python
/home/winstonadmin/winston-acceptance-20261207/face/verify.py
/home/winstonadmin/winston-acceptance-20261207/face/models
/home/winstonadmin/winston-acceptance-20261207/face/private
```

Enable Pi-local camera consent, then enroll only after explicit participant
consent:

```bash
PY=/home/winstonadmin/winston-acceptance-20261207/face/.venv/bin/python
F=/home/winstonadmin/winston-acceptance-20261207/face

$PY $F/verify.py enable --consent
$PY $F/verify.py status
$PY $F/verify.py enroll --profile nathan-test --consent --timeout 20
```

Without that state, enrollment and verification refuse before importing OpenCV
or opening `/dev/video0`. To revoke all later opens:

```bash
$PY $F/verify.py disable
```

Verify once:

```bash
$PY $F/verify.py verify --profile nathan-test --timeout 8 --threshold 0.55
```

Delete the template:

```bash
$PY $F/verify.py delete --profile nathan-test
$PY $F/verify.py verify --profile nathan-test   # status: not_enrolled
```

Every command prints one JSON object with:

```text
status, occurred_at, duration_ms, reason
```

Possible statuses are `match`, `no_match`, `no_face`, `multiple_faces`,
`inconclusive`, `not_enrolled`, and `camera_unavailable`. Verification adds
the similarity and frame-count evidence. OpenCV models and the capture are
released in `finally`; no frame is written by the one-shot commands.

For Prompt 2, call the Python function `verify_once` in
`briefing_arrival.verify`:

```python
result = verify_once(
    profile="craig",
    models=Path("/private/path/models"),
    private_dir=Path("/private/path/private"),
    camera=0,
    timeout=8,
    threshold=0.55,
)
```

The touch/arrival adapter may use only `result["status"]` and the non-sensitive
summary fields. It must not treat `match` as authentication, approval, or
liveness.

## Runtime, models and licences

- Debian/Raspberry Pi OS, Python 3.13.5.
- `opencv-python-headless` 4.12.0.88, Apache-2.0.
- NumPy 2.2.4, BSD-3-Clause.
- YuNet `face_detection_yunet_2023mar.onnx`, OpenCV Zoo, MIT:
  SHA-256 `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4`.
- SFace `face_recognition_sface_2021dec.onnx`, OpenCV Zoo, Apache-2.0:
  SHA-256 `0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79`.
- Model licences were downloaded with the models and retained in the private
  model directory. See the official model directories:
  <https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet>
  and
  <https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface>.

## Hardware observed on Nathan's Pi

- USB ID `32e6:9221`, `Web Camera: Web Camera`.
- Capture `/dev/video0`; metadata-only `/dev/video1`.
- UVC driver; native MJPEG 1920x1080 at 30 fps.
- One-shot checks request 640x480 and 15 fps.
- `winstonadmin` already belongs to the `video` group.
- No process owned `/dev/video0` before the check, and it was free after every
  successful invocation, unplug, timeout-side cleanup, and deletion.
- The live preview initially overexposed; after Nathan adjusted the live view,
  quality was accepted.

## 7 December 2026 physical results

| Scenario | Result | Duration |
| --- | --- | ---: |
| Nathan enrollment | `match`, 6 one-face frames | 1.647 s |
| Nathan normal pose 1 | `match`, median 0.7908 | 1.648 s |
| Nathan normal pose 2 | `match`, median 0.7893 | 1.525 s |
| Nathan normal pose 3 | `match`, median 0.7827 | 1.542 s |
| Empty chair | `no_face`, 21 no-face frames | 3.423 s |
| Nathan looking away | `no_face`, 36 no-face frames | 5.385 s |
| Amanda alone, consenting | `no_match`, median 0.2006 | 1.648 s |
| Nathan and Amanda | `multiple_faces`, 59 multiple-face frames | 8.397 s |
| Clear photo of Nathan | **`match`**, median 0.6906 | 1.649 s |
| Webcam unplugged | `camera_unavailable` | 0.122 s |
| First check after reconnect | borderline `no_match`, median 0.5446 | 1.636 s |
| Nathan after reconnect, clean pose | `match`, median 0.6412 | 1.646 s |
| Template deleted, verify again | `not_enrolled` | 0.000 s |

The accepted photo is an explicit limitation: this check has no liveness or
anti-spoof capability. Use it only to decide whether to offer a greeting/manual
interaction, never to approve, send, unlock, repair, pay, or establish identity.

## Private live preview

The optional `preview.py` is for camera placement only:

```bash
ssh -L 127.0.0.1:8767:127.0.0.1:8767 -o HostName=192.168.3.234 winston-admin \
  "$PY $F/preview.py --port 8767 --once"
```

Open `http://127.0.0.1:8767/`, then close the page. `--once` stops the server
after the first stream disconnects. The current physical check also confirmed
that the preview needed to be the only stream client; camera access is
single-consumer.

## Still to test on Craige's desk

- Repeat the normal-pose burst under Craige's actual desk lighting and camera
  position.
- Choose a profile threshold for Craige; 0.55 is only the trial value that
  passed this one-chair checkpoint.
- Test glasses, hat, low evening light and a camera movement/reseat.
- Decide the Welcome enrollment wording, privacy pause state and exact storage
  path before the first real profile is created.

The enrollment template is private test data. The temporary `nathan-test.npy`
and `nathan-test.json` were deleted and the next check returned
`not_enrolled`. The `private` directory is mode `0700`; templates and metadata
were mode `0600`. It is outside Git, mail archives, normal project backups and
diagnostic logs.

## Welcome's face step (28 December 2026)

`session.py` is what Welcome on his PC uses. The camera has one owner at a time, so while the preview is open this one
program holds it: it sends the picture frame by frame, reports how many faces it sees and where (the page draws its mesh
there), and takes the four poses (front, left, right, chin up) from its own frames. Nothing is saved until the last pose;
then one averaged template is written in the same two files `verify.py` reads, and his consent is recorded, since he chose
"Learn my face". A turned pose is only blended in when it still looks like the front shot. The fresh check afterwards is
`verify.py verify --purpose authorized_retest`, run alone after the preview has let go of the camera.

Only the job gate starts it (`camera_preview_start` from his paired PC), it listens on 127.0.0.1 only, and it stops when
told, when nobody has asked it anything for 40 seconds, or after five minutes. On the Pi it lives in
`/var/lib/winston/face` (programs, `models/`, `.venv/` owned by root; `private/` open only to the gate's account), put
there by `update_winston.py`. Proven so far with a pretend camera only; the first run on the real webcam is still to do.

The tap-time check in `winston_touch.py` still reads its own `--face-root`. Until that points at the same folder and
account, a face learned in Welcome is used for Welcome's own check only.

## Existing arrival prototype

`arrival.py` remains a separate future background arrival experiment. Prompt 2
may adapt its event timing, but this one-shot checkpoint does not start it,
install a service, or call the touch route.
