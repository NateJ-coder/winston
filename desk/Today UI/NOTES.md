# The home screen

`desk/index.html` is Winston's home screen. Opened by the Winston app it is **live** (22 December 2026): his own list, his appointments and Winston's work, all kept on his PC. `Winston/winston/day.py` supplies it and saves every change.

Opened any other way (serve `desk/` in a browser), it shows invented days under a "Sample data" label and saves nothing.

## What is live

- **Tasks**, in `tasks.db` in Winston's data folder. "Later" hides a task until tomorrow and leaves its due date alone. "I'm waiting on" takes it off today.
- **What Winston asks him**: approvals and troubleshooting questions come first on Today, one at a time, with every detail listed. A request that ran out isn't offered again; Winston says so once.
- **Winston's work**: what he's doing and has done, in plain words.
- **Appointments**, once he has signed in to Microsoft with "See your appointments". Read every 5 minutes, never saved. Not yet tried on a real calendar.
- **Find a file**: searches the folders Winston may use and opens the file. Programs are only ever shown in their folder.
- **Ask Winston** understands "remind me to…" with a plain date at the end, "find…", "Just let Nate know…" and questions about what he can do. For anything else he says he can't answer here yet, and offers to put it on the list.

The Calendar page appears once a calendar is connected. The Email page is only in the sample: nothing real feeds it yet.

**Developer preview:** `index.html?preview` adds switches for a quiet or very busy day, the time of day (including the morning briefing), and something urgent.

The previous home screen is in `desk/Old UI/`. Nothing uses it, so it can be deleted. Its Messages, Memory, Jobs, Research and Create pages were samples and are not in the new menu.

## The rules it follows

- The look follows the walkthrough: one centred column, and Winston in his arch.
- Each topic has its own rounded block. The main one is tinted, and short ones are a single bar. Use `mainBlock()` and `block()` in `today.js`.
- Today shows one main item with its buttons, up to two after it, the next appointment, and a count of the rest.
- Tasks open by themselves, with a Back button that names where it goes. The menu is always visible, and the page he's on is filled in.
- Ask Winston is at the bottom of every page. The first Tab or the `/` key goes to it.
- The morning briefing shows one item at a time. The end of the day shows what got done and what's first tomorrow.
- Winston makes one suggestion at a time, only during the day. "Not now" lasts the day.
- Only something urgent interrupts, and only it uses the strong colour. It fills the top of Today until it's answered, and stays at the top of the other pages.
- Done and Later can be undone for 8 seconds.
- No text is smaller than 18px, and there are no badges.
- Winston moves once when something changes, then stays still.

## When Winston moves

`gestures.js` decides, `winston.js` moves him, and `today.js` says what happened. The same reason never moves him twice, and nothing loops.

| Movement | When | Then |
| --- | --- | --- |
| Bow | First look each morning, afternoon and evening, the start of the briefing, and Good night | Rests |
| Shows something | A new question or approval, the list in the briefing, something urgent. Cuts in on anything else | Rests, or goes back to work |
| Thinks | He was asked something, or a file search, and it takes longer than half a second | Holds hand to chin until he knows, then raises a finger |
| Types | A job is running | Holds still at the typewriter until it's finished |
| Tea | Nothing needs Craige. At most every 45 minutes, never while working | Rests |

With Windows' animations off he changes pose without moving. `index.html?preview` has a button for each movement.

## Files

| File | What it does |
| --- | --- |
| `../index.html`, `today.css` | The page and its look |
| `today.js` | What shows when, and the buttons |
| `Winston/winston/day.py` | The real day behind it. Tested by `Winston/tests/test_day.py` |
| `gestures.js` | Which movement he makes, and when. Tested by `gestures.test.js` (`node --test`) |
| `winston.js` | 3D Winston. Everything he needs is in `../assets/three`, so he works without internet |
| `make_sample.py` | Makes `sample-days.js`, using the real priority rules in temporary stores |

## Not connected yet

- Tasks from email, WhatsApp, voice and cases. The Pi can't add to this list yet, so "remind me" by voice doesn't reach it.
- Emails that need an answer, and suggestions.
- Urgent interruptions, and "Remind me in 10 minutes". Both are only in the sample.

"Renew the fire extinguisher contract" is no longer ranked as a fire: see `NOT_DANGER` in `priorities.py`.
