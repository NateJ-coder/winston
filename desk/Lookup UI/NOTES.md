# Winston Lookup

Ask a question, get a short answer with a picture, videos and a source for every sentence. Open
`/Lookup%20UI/lookup.html#t=…` through the running Winston service. Type "look up ..." in Ask Winston or
Ctrl+Alt+W to arrive with the question already asked. On WhatsApp the Pi answers by itself, so it works with his PC off. Opening the page directly from
the folder keeps the labelled saved-answer demo available.

It accepts live questions, including the opening question and "Where do they live today?". If a required
passage is absent, sources cannot be reached, or the question is not supported, it returns a clear message
rather than guessing. The saved `sample-data.js` remains the direct-open fallback and result-contract example.

## Where an answer comes from

| Question | Where it goes |
| --- | --- |
| A plain "what is ..." | Wikipedia, quoted word for word. Free, no key (`lookup_answers.py`) |
| Current, legal, local, about money, or nothing on Wikipedia | The whole web through Claude's web search (`lookup_web.py`). Needs the Claude key. $10 for 1,000 searches plus reading, at most 4 searches a question |
| About his own files, mail, owners, tenants or units | Nowhere. It says so |

`lookup_desk.py` chooses. A sentence or figure without a cited passage is dropped. Only the question leaves, without email
addresses or long numbers.

Pictures: Wikimedia Commons and Openverse, with credit and licence, no key. Videos: YouTube's own search when a YouTube key
is saved in Settings; otherwise only videos the web search came across, each checked with YouTube. They play here through
youtube-nocookie.com. Google's web and image search API is closed to new users and stops on 1 January 2027, so it isn't used.

## Winston explains it out loud

"Explain it to me" under the question. Claude (Haiku) turns the finished answer into three to six short spoken lines, each about one
part of the page (`lookup_walk.py`). It gets only what is on the page. A line with a figure that isn't there is swapped for the page's
own sentence, and without Claude he reads the main sentences as they are. The desk unit speaks the lines in his chosen voice and says
which one he is on (`_tell` in `pi/winston_talk.py`), and the page lights up that part. Stop, Esc, a tap on Winston or a new question
ends it. Quiet evenings don't stop it, because he asked. When he can't speak (a call, "be quiet", no desk unit, the day's voice limit), the same lines show at reading pace with a Next button.
One explanation is at most 950 characters of voice credit, about a minute.

The small model on the desk unit isn't used here: a lookup needs the internet anyway, and in our tests it bent the meaning more often.

## Files

| File | What it does |
| --- | --- |
| `lookup.html`, `lookup.css` | The page and its look, following the walkthrough |
| `sample-data.js` | The direct-open fallback and example result contract |
| `winston-source.js` | Replaces `window.LookupSource` through Winston's authenticated local service |
| `../Today UI/winston.js` | Winston himself, thinking while he searches and showing while he explains |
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

`explain` is optional: `start(result)` promises `{ walk, lines: [{ part, say }], aloud }`, `where(walk)` promises `{ line, state }`, and `stop()`. Without it there is no Explain button.

A `result` has:

- `id`, `question`
- `image` (optional): `src`, `alt`, `caption`, `credit`, `url`, `licence`, `licenceUrl`, and `position` to choose which part stays when it is trimmed
- `sources`: each with `title`, `publisher`, `url` and an optional `date`, under a short key
- `facts` (optional): up to four figures, each with `value`, `label` and `evidence`
- `chapters`: at least one, each with `id`, `title`, `sentences` and an optional `open`. The first shows on arrival. With only one, the chapter buttons are left out.
- `media` (optional): any number of items

A sentence has `text` and `evidence`: the `source` key, `passage` (a list of exact quotes) and an optional `note`.

A media item has `type` (`video`, `short`, `image` or `article`), `title`, `publisher` and `url`. Optional: `site`, `duration`, `thumbnail`, `position`, `alt`, `licence`, `licenceUrl`. To play or enlarge it here, add `file`, or `youtube` with the video's ID. Without either, it links to its own page.

## Rules for answers

- Every factual sentence has its own passage that supports it. The page doesn't check this; retrieval must.
- A reason a trait evolved needs evidence for that reason. Otherwise, say what is known and put the rest in `open`.
- Quote exactly, and mark missing words with "…".

YouTube won't play inside a page opened from a folder, so the short shows a link there. Serve `desk/` and it plays in the page.
