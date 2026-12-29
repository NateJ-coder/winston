#!/usr/bin/env python3
"""Try Winston's microphones, touch sensor and camera on the Pi, one after the other.

Started from the laptop by "Test Winston Pi.cmd", which speaks every SAY line and keeps the photo and the recording.
It needs no password and changes nothing: no settings, no services. Lines that start with FILE carry a file back.
"""
import array
import base64
import glob
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import wave

RATE = 48000
FACE = "/home/winstonadmin/winston-acceptance-20261207/face"
results = []


def show(text):
    print(text, flush=True)


def say(text, wait=True):
    """Spoken by the laptop. Waits about as long as it takes to say, so his voice never lands in a recording."""
    show("SAY " + text)
    if wait:
        time.sleep(1.2 + len(text) * 0.075)


def result(part, ok, text):
    """`ok` is True, False, or None for something that couldn't be tried."""
    results.append((part, ok, text))
    show(f"{'OK  ' if ok else 'SKIP' if ok is None else 'BAD '} {part}: {text}")


def send(name, data):
    show(f"FILE {name} {base64.b64encode(data).decode()}")


def run(*args, timeout=10):
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return done.returncode, done.stdout + done.stderr
    except (OSError, subprocess.SubprocessError) as exc:
        return -1, str(exc)


# ------------------------------------------------------------------ microphones
def mic_card(listing):
    found = re.search(r"^card (\d+): \S*(?:googlevoi|voicehat)\S*", listing, re.M | re.I)
    return found and found[1]


def record(card, seconds):
    path = tempfile.mktemp(suffix=".wav")
    code, said = run("arecord", "-q", "-D", f"plughw:{card}", "-c2", "-r", str(RATE), "-f", "S32_LE", "-d", str(seconds), path, timeout=seconds + 10)
    try:
        if code:
            raise RuntimeError(said.strip()[:200])
        with wave.open(path) as w:
            data = array.array("i", w.readframes(w.getnframes()))
        return data[0::2], data[1::2]
    finally:
        if os.path.exists(path):
            os.unlink(path)


def cleaned(samples, cut=150.0):
    """Without the slow rumble these microphones have below 200 Hz. The first tenth is the microphone waking up."""
    k = math.exp(-2 * math.pi * cut / RATE)
    out, last, y = [], 0, 0.0
    for x in samples:
        y = k * (y + x - last)
        last = x
        out.append(y)
    return out[RATE // 10:]


def level(samples):
    """Loudness in dB below full scale."""
    if not samples:
        return -200.0
    return 20 * math.log10(max(1e-9, math.sqrt(sum(x * x for x in samples) / len(samples)) / 2 ** 31))


def loudest(samples, piece=RATE // 20):
    return max((level(samples[i:i + piece]) for i in range(0, max(1, len(samples) - piece), piece)), default=-200.0)


def judge_mics(quiet, left, right, speech):
    """Each argument is (left dB, right dB): quiet and speech are averages, the taps are their loudest moment."""
    out = []
    for name, at, pins in (("left", 0, "blue wire to pin 38, white 3.3 V, and L/R to ground"), ("right", 1, "blue wire to pin 38, white 3.3 V, and L/R to 3.3 V")):
        if quiet[at] < -150 and speech[at] < -150:
            out.append((f"{name} microphone", False, f"silent. Check its {pins}."))
        else:
            out.append((f"{name} microphone", speech[at] - quiet[at] > 4, f"your voice is {speech[at] - quiet[at]:.0f} dB above the quiet room"
                        + ("." if speech[at] - quiet[at] > 4 else ", which is too little. Is its hole covered?")))
    apart = left[0] - left[1], right[1] - right[0]
    if apart[0] > 3 and apart[1] > 3:
        out.append(("left and right", True, f"each tap is louder on its own side, by {apart[0]:.0f} and {apart[1]:.0f} dB."))
    elif apart[0] < -3 and apart[1] < -3:
        out.append(("left and right", False, "the two are swapped, or you tapped them the other way round."))
    else:
        out.append(("left and right", False, "I can't tell them apart. Check the L/R jumpers, or tap closer to each one."))
    return out


def voice_file(left, right):
    """What the microphones heard, loud enough to listen to: one channel, 16 kHz."""
    mixed = [a + b for a, b in zip(cleaned(left), cleaned(right))]
    small = [sum(mixed[i:i + 3]) / 3 for i in range(0, len(mixed) - 2, 3)]
    top = sorted(abs(x) for x in small)[int(len(small) * 0.999)] or 1
    path = tempfile.mktemp(suffix=".wav")
    with wave.open(path, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(RATE // 3)
        w.writeframes(array.array("h", (int(max(-1, min(1, x / top * 0.8)) * 32767) for x in small)).tobytes())
    data = open(path, "rb").read()
    os.unlink(path)
    return data


def microphones():
    code, listing = run("arecord", "-l")
    card = mic_card(listing)
    if not card:
        result("microphones", False, "the sound card didn't load after the restart. " + " ".join(listing.split())[:160])
        return None
    result("sound card", True, f"loaded by itself after the restart (card {card}).")
    say("Microphones. Please be quiet for a moment.")
    quiet = record(card, 3)
    say("Tap next to the left microphone a few times, starting now.")
    left = record(card, 4)
    say("Now the right one.")
    right = record(card, 4)
    say("Now talk normally, from about where your dad will sit.")
    speech = record(card, 6)
    say("Thank you.", wait=False)
    clean = lambda pair: [cleaned(side) for side in pair]
    q, sp = [level(s) for s in clean(quiet)], [level(s) for s in clean(speech)]
    for row in judge_mics(q, [loudest(s) for s in clean(left)], [loudest(s) for s in clean(right)], sp):
        result(*row)
    show(f"     levels: quiet {q[0]:.0f}/{q[1]:.0f}, voice {sp[0]:.0f}/{sp[1]:.0f} dB")
    send("voice.wav", voice_file(*speech))
    return card


# ------------------------------------------------------------------ touch
def pin():
    """The touch pin's level. pinctrl only looks, so Winston's own touch service keeps the pin."""
    _, said = run("pinctrl", "get", "17", timeout=3)
    found = re.search(r"\|\s*(hi|lo)\b", said)
    return None if not found else found[1] == "hi"


def watch(seconds, idle, read=pin, clock=time.monotonic, nap=time.sleep):
    """How long each touch lasted while watching. A touch still going at the end counts too."""
    touches, began, end = [], None, clock() + seconds
    while clock() < end:
        down, now = read() != idle, clock()
        if down and began is None:
            began = now
        elif not down and began is not None:
            touches.append(now - began)
            began = None
        nap(0.004)
    if began is not None:
        touches.append(clock() - began)
    return touches


def judge_taps(wanted, touches):
    if wanted == "hold":
        good = len(touches) == 1 and touches[0] >= 2.5        # the same as winston_touch.py: a hold has to be meant
        return good, f"held for {max(touches, default=0):.1f} seconds" + ("" if len(touches) < 2 else f", but it let go {len(touches) - 1} time(s)") + "."
    return len(touches) == wanted, f"felt {len(touches)} of {wanted}" + (f", the shortest {min(touches) * 1000:.0f} ms" if touches else "") + "."


def service_saw(since):
    code, said = run("journalctl", "-u", "winston-touch", "--since", f"@{int(since)}", "-o", "cat", "--no-pager")
    return re.findall(r"PUBLISHED (\w+)", said) if code == 0 and "No journal files" not in said and "not seeing messages" not in said else None


def touch(card):
    if pin() is None:
        return result("touch", None, "this account can't read the pin.")
    say("Touch sensor. Keep your hands off it for a few seconds.")
    levels = [pin() for _ in range(9)]
    idle = levels.count(True) > 4
    began = time.time()
    stray = watch(8, idle)
    result("hands off, microphones off", not stray, "steady." if not stray else f"{len(stray)} touch(es) nobody made. Look for a loose joint on power or ground.")
    if idle:
        show("     the sensor rests high and drops when touched. Winston handles that either way.")
    total = 0
    for name, words, wanted, seconds in (("one tap", "Tap it once.", 1, 4), ("two taps", "Tap it twice.", 2, 4), ("three taps", "Three times.", 3, 5),
                                         ("press and hold", "Press, and hold for three seconds.", "hold", 7)):
        say(words, wait=False)
        touches = watch(seconds + 1, idle)
        total += len(touches)
        result(name, *judge_taps(wanted, touches))
    if not total:
        show("     nothing was felt at all: check pin 11 for the signal, pin 1 for power and pin 6 for ground.")
    if card:
        say("Hands off again. The microphones are running now.")
        listening = threading.Thread(target=lambda: record(card, 9), daemon=True)
        listening.start()
        time.sleep(0.5)
        stray = watch(8, idle)
        listening.join(5)
        result("hands off, microphones on", not stray, "steady." if not stray else f"{len(stray)} touch(es) nobody made. Move the signal wire away from the green clock wire.")
    active = run("systemctl", "is-active", "winston-touch")[1].strip()
    saw = service_saw(began)
    result("Winston's touch service", active == "active" and (saw is None or bool(saw) or not total),
           f"{active}" + ("." if saw is None else f", and it understood: {', '.join(saw) or 'nothing'}."))
    if saw and saw[0] == "wake":
        show("     (the first touch after a rest only wakes him, so \"wake\" is right)")


# ------------------------------------------------------------------ camera
CAMERA = r'''
import sys, time, cv2
cap = cv2.VideoCapture(int(sys.argv[1]), cv2.CAP_V4L2)
cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG")); cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280); cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
if not cap.isOpened(): print("CLOSED"); sys.exit()
def grab(seconds):
    good = bad = 0; slow = 0.0; last = None; end = time.time() + seconds; at = time.time()
    while time.time() < end:
        ok, frame = cap.read(); now = time.time(); slow = max(slow, now - at); at = now
        if ok and frame is not None: good += 1; last = frame
        else: bad += 1; time.sleep(.05)
        if bad > 40: break
    return good, bad, slow, last
grab(2)
good, bad, slow, frame = grab(3)
if frame is None: print("NOPICTURE"); sys.exit()
grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
print("STILL", good, bad, round(slow, 2), frame.shape[1], frame.shape[0], round(float(grey.mean())), round(float(cv2.Laplacian(grey, cv2.CV_64F).var())), flush=True)
cv2.imwrite(sys.argv[2], frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
print("WIGGLE", flush=True); time.sleep(6)
good, bad, slow, _ = grab(9)
print("MOVED", good, bad, round(slow, 2), flush=True); cap.release()
'''


def judge_still(values):
    good, bad, slow, wide, high, light, sharp = values
    notes = ([] if light > 25 else ["very dark"]) + ([] if light < 235 else ["washed out"]) + ([] if sharp > 15 else ["soft, so try turning the lens"])
    return bad == 0 and good >= 15 and not notes, f"{wide:.0f} by {high:.0f}, {good / 3:.0f} pictures a second" + (f", {bad:.0f} dropped" if bad else "") + (", " + ", ".join(notes) if notes else "") + "."


def judge_moved(values):
    good, bad, slow = values
    fine = bad == 0 and slow < 1 and good > 40
    return fine, "the picture stayed while the cable moved." if fine else f"the picture broke up while the cable moved ({bad:.0f} dropped, longest gap {slow:.1f} s). Redo the joint you touched last."


def cameras():
    found = []
    for path in sorted(glob.glob("/sys/class/video4linux/video*"), key=lambda p: int(re.search(r"\d+$", p)[0])):
        device = os.path.realpath(path + "/device")
        try:
            name, index = open(path + "/name").read().strip(), open(path + "/index").read().strip()
        except OSError:
            continue
        if "/usb" in device and index == "0":            # the Pi has video devices of its own that aren't cameras
            found.append((int(re.search(r"\d+$", path)[0]), name, device))
    return found


def usb_trouble():
    code, said = run("journalctl", "-k", "-b", "-o", "cat", "--no-pager")
    return [line for line in said.splitlines() if re.search(r"usb .*(error|disconnect|not accepting|unable to enumerate|over-?current)", line, re.I)] if code == 0 else []


def usb_short():
    """Looks before anything else: a port that keeps cutting out means the cable in it is shorted. True when it is."""
    count = lambda: sum("over-current" in line for line in usb_trouble())
    before = count()
    time.sleep(5)
    after = count()
    if after > before:
        say("Stop. Unplug the camera now. That USB port is still drawing too much current.")
        result("USB port", False, f"still cutting out: {after} times since the start, {after - before} of them in the last 5 seconds.")
        return True
    result("USB port", not after, "no overload." if not after else f"cut out {after} times earlier, but it's quiet now.")
    show("     cameras seen: " + (", ".join(name for _, name, _ in cameras()) or "none"))
    return False


def camera():
    found = cameras()
    trouble = usb_trouble()
    if not found:
        result("camera", False, "the Pi doesn't see it. " + ("USB says: " + trouble[-1][:140] if trouble else "Nothing on USB at all, so check red (5 V) and black (ground) first, then that green and white aren't swapped."))
        return
    number, name, device = found[0]
    speed = ""
    while device not in ("/", "") and not speed:
        try:
            speed = open(device + "/speed").read().strip()
        except OSError:
            device = os.path.dirname(device)
    result("camera on USB", speed != "12", f"{name}" + (f", {speed} Mbit" if speed else "") + ("." if speed != "12" else ". That's the slow speed, which points to a poor green or white joint."))
    python = FACE + "/.venv/bin/python"
    if not os.path.exists(python):
        return result("picture", None, "the camera software isn't where I expect it.")
    say("Camera. Please sit in front of it for five seconds.")
    photo = tempfile.mktemp(suffix=".jpg")
    child = subprocess.Popen([python, "-c", CAMERA, str(number), photo], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    guard = threading.Timer(60, child.kill)
    guard.start()
    told = False
    try:
        for line in child.stdout:
            word, *values = line.split()
            if word in ("CLOSED", "NOPICTURE"):
                told = True
                result("picture", False, "the camera is there but won't open. Something else may be using it." if word == "CLOSED" else "the camera opened but sent no picture. Check the green and white wires.")
            elif word == "STILL":
                result("picture", *judge_still([float(v) for v in values]))
            elif word == "WIGGLE":
                if os.path.exists(photo):
                    send("photo.jpg", open(photo, "rb").read())
                say("Now gently wiggle the camera cable where you joined it, until I say stop.", wait=False)
            elif word == "MOVED":
                told = True
                say("Stop.", wait=False)
                result("cable", *judge_moved([float(v) for v in values]))
        child.wait()
        if not told:
            result("cable", False, "the camera dropped out completely while the cable moved.")
    finally:
        guard.cancel()
        if os.path.exists(photo):
            os.unlink(photo)
    new = len(usb_trouble()) - len(trouble)
    if new > 0:
        show(f"     USB complained {new} time(s) during the test: {usb_trouble()[-1][:140]}")


def main():
    parts = [p for p in sys.argv[1:] if p in ("mics", "touch", "camera")] or ["mics", "touch", "camera"]
    show(f"Winston's Pi, {run('uptime', '-p')[1].strip()}")
    power = run("vcgencmd", "get_throttled")[1].strip()
    result("power", None if "=" not in power else power.endswith("=0x0"), "good since it started." if power.endswith("=0x0") else f"{power}. The supply dipped, or this can't be read.")
    if usb_short() and "camera" in parts:
        parts.remove("camera")
        show("     the camera test is skipped until the cable is fixed.")
    card = mic_card(run("arecord", "-l")[1])
    for part, work in (("mics", microphones), ("touch", lambda: touch(card)), ("camera", camera)):
        if part not in parts:
            continue
        show(f"\n== {part}")
        try:
            work()
        except Exception as exc:                       # one broken part must not stop the others
            result(part, False, f"the test itself failed: {type(exc).__name__}: {exc}")
    bad = [part for part, ok, _ in results if ok is False]
    show("\nRESULT " + ("everything passed" if not bad else "look at: " + ", ".join(bad)))
    say("All done. Everything passed." if not bad else f"All done. {len(bad)} thing{'s' if len(bad) > 1 else ''} to look at: " + ", ".join(bad) + ".", wait=False)


if __name__ == "__main__":
    main()
