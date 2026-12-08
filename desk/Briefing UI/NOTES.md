# The morning briefing

A prototype of Winston greeting Craige, bringing up one thing at a time, and waiting for answers. Everything in it is invented. The desk home screen doesn't link to it yet.

From the repository folder:

    python -m http.server 8124 --bind 127.0.0.1 --directory desk

Then open <http://localhost:8124/Briefing%20UI/briefing.html>. Press **Craige sits down**, then **Begin**. **Full screen** hides the demo controls. To be invited twice in one day, press **Forget today's answer**.

To try it without sound, set Voice to Silent. Each line then waits until you press **Finish this line**. Type what Craige says in the box, such as "next point" or "that's enough".

## How it behaves

- "Not today" stops every invitation for the rest of the local date, morning and evening.
- Starting the briefing, by Begin or "Catch me up", stops further invitations that morning, even if he ends early. The evening is counted separately.
- Both survive a restart and clear on the next local date. "Catch me up" always works.
- An unanswered invitation goes away 45 seconds after Winston asks. That doesn't count as "Not today".
- A point that asks something waits for as long as it takes. One that only informs moves on when Winston has finished.
- Opening the draft holds the briefing. Afterwards he is on the same point and chooses Continue.
- Opening the draft is recorded as viewed. Nothing here can approve or send.
- Resume starts again from the sentence that was cut off.
- Skipping a question counts as leaving it for later, and the closing sentence says so.

## Files

| File | What it does |
| --- | --- |
| `engine.js` | The conversation. Every button and phrase goes through `act()`. No page or sound code. |
| `points.js` | What Winston says. The appointment and follow-up come from `../Today UI/sample-days.js`. |
| `surface.js`, `briefing.css` | The briefing screen |
| `voice.js` | The stand-in voice |
| `briefing.html`, `demo.js` | The pretend desk and the demo controls |
| `engine.test.js` | `node --test "desk/Briefing UI/engine.test.js"` |

## Simulated for now

| Piece | Now | Needed |
| --- | --- | --- |
| Arrival | A button. The period is always "morning". | The Pi calls `act("arrive")` during the chosen hours. Pass `period: "evening"` to `Briefing.create()` for the evening. |
| Screen | This window, or a separate window you drag across yourself. The new window takes the focus. | The Windows worker places it on the chosen screen and keeps his work focused. Welcome has no screen choice yet. |
| Voice | The browser's | Anything with `say()` and `stop()`, as described at the top of `engine.js` |
| Listening | Typed, and only whole phrases it knows | Speech passed to `hear()` |
| "Not today" and covered mornings | Saved in this browser | Saved where the Pi and the worker both see it |
| "Have it ready" | Only remembered until the briefing ends | A real request for the claim file |
| Points | Three written by hand around the sample data | `brief()` in `core/winston_core/priorities.py`, and a way to write the spoken lines |

The picture's fonts aren't on Windows, so it uses Sitka and Bahnschrift, which are. For an exact match, add Source Serif and Roboto Condensed to the project.
