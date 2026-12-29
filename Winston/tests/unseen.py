"""Import this and no test draws on the screen of whoever sits at this PC.

On 29 December a practice answer ("It says the upload failed.") came up on Nate's own screen while he was trying the real Winston,
and he took it for Winston's. So a test's cards go nowhere: this takes the place of the thread that draws them, and answers the one
question that thread is asked (has the card gone from the screen?). A test that has to show something real must say "Practice" on it.
"""
import queue
import threading

from winston import screenui


def _nowhere(events: queue.Queue):
    def drain():
        while True:
            painted = getattr(events.get(), "painted", None)
            if painted is not None:
                painted.set()
    thread = threading.Thread(target=drain, name="unseen-overlay", daemon=True)
    thread.start()
    return thread


screenui.start_overlay = _nowhere
