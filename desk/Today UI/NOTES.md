# The home screen

`desk/index.html` is Winston's home screen. It opens the walkthrough first if that hasn't been finished on the device. Until the real briefing is connected, everything on it is invented, and nothing is saved: reloading starts again.

Serve `desk/` and open it in a browser. It opens on the busy sample during the day. The "Sample data" label stays until the real briefing is connected.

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

## Files

| File | What it does |
| --- | --- |
| `../index.html`, `today.css` | The page and its look |
| `today.js` | What shows when, and the buttons |
| `winston.js` | 3D Winston. He needs internet for now; without it, his picture shows |
| `make_sample.py` | Makes `sample-days.js`, using the real priority rules in temporary stores |

## Connecting it later

- `day.brief` has the same shape as `brief()` in `core/winston_core/priorities.py`, so the real briefing can replace it.
- Events, email, finished work and suggestions need their own sources. Their sample shapes are in `make_sample.py`.
- Done, Later and "Is this still needed?" must be saved through the task store.
- The clock is fixed for each time of day. Use the real time.
- The Ask bar, "Yes please" and "Remind me in 10 minutes" only show a message.

## Fix before urgent items can interrupt

The priority rules treat any task containing "fire" as a safety matter. "Renew the fire extinguisher contract" was ranked urgent, so it would interrupt. The rules were not changed here.
