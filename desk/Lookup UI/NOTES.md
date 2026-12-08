# Winston Lookup

A live first retrieval path for asking a question and checking the answer against its sources. Open
`/Lookup%20UI/lookup.html#t=…` through the running Winston service. Winston retrieves and quotes a
versioned Wikipedia article; the desk home screen doesn't link to it yet. Opening the page directly from
the folder keeps the labelled saved-answer demo available.

It accepts live questions, including the opening question and "Where do they live today?". If a required
passage is absent, sources cannot be reached, or the question is not supported, it returns a clear message
rather than guessing. The saved `sample-data.js` remains the direct-open fallback and result-contract example.

## Files

| File | What it does |
| --- | --- |
| `lookup.html`, `lookup.css` | The page and its look, following the walkthrough |
| `sample-data.js` | The direct-open fallback and example result contract |
| `winston-source.js` | Replaces `window.LookupSource` through Winston's authenticated local service |
| `lookup.js` | Draws answers and runs the page. Holds no facts. |
| `media/` | Photos and a clip from Wikimedia Commons, made smaller. Credits are in `sample-data.js`. |

## Connecting live retrieval

Provide `window.LookupSource` before `lookup.js` loads:

| Part | What it is |
| --- | --- |
| `label` | The note at the top right. Use `""` when answers are live. |
| `opening` | The question to open with |
| `suggestions(result)` | A list of follow-up questions to offer. It can be empty. |
| `ask(question, previous)` | A promise of `{ result }`, or `{ message }` when there is no answer. Reject it if the lookup failed. `previous` is the answer on screen. |

A `result` has:

- `id`, `question`
- `image` (optional): `src`, `alt`, `caption`, `credit`, `url`, `licence`, `licenceUrl`, and `position` to choose which part stays when it is trimmed
- `sources`: each with `title`, `publisher` and `url`, under a short key
- `chapters`: at least one, each with `id`, `title`, `sentences` and an optional `open`. The first shows on arrival. With only one, the chapter buttons are left out.
- `media` (optional): any number of items

A sentence has `text` and `evidence`: the `source` key, `passage` (a list of exact quotes) and an optional `note`.

A media item has `type` (`video`, `short`, `image` or `article`), `title`, `publisher` and `url`. Optional: `site`, `duration`, `thumbnail`, `position`, `alt`, `licence`, `licenceUrl`. To play or enlarge it here, add `file`, or `youtube` with the video's ID. Without either, it links to its own page.

## Rules for answers

- Every factual sentence has its own passage that supports it. The page doesn't check this; retrieval must.
- A reason a trait evolved needs evidence for that reason. Otherwise, say what is known and put the rest in `open`.
- Quote exactly, and mark missing words with "…".

YouTube won't play inside a page opened from a folder, so the short shows a link there. Serve `desk/` and it plays in the page.
