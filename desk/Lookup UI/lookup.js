// Draws a Lookup answer and runs the page. It holds no facts: every word of an answer comes from window.LookupSource.
// Text is always added as text, never as HTML, and only web links are followed, because live results come from outside.
(() => {
  const $ = id => document.getElementById(id);
  const source = window.LookupSource, beside = matchMedia("(min-width: 1160px)");
  const turns = [];            // each: { result, chapter, scroll }
  let at = -1, opened = null, asking = 0;

  // ---------------------------------------------------------------- Winston
  // The same movements as on Today (../Today UI/gestures.js). He is fetched the first time he is needed, and until then
  // what he should do waits for him in winstonMoods.
  let leaving = 0, fetched = false;
  window.winstonMoods = [];
  const tellWinston = detail => window.winstonMoods ? window.winstonMoods.push(detail) : document.dispatchEvent(new CustomEvent("winston:mood", { detail }));
  /** Shows him, or lets him finish what he is doing and go. */
  function helper(on) {
    clearTimeout(leaving);
    if (!on) { leaving = setTimeout(() => $("helper").classList.remove("on"), 3000); return; }
    if (!fetched && location.protocol !== "file:") { fetched = true; import("../Today UI/winston.js").catch(() => {}); }      // without him, his picture stands there
    $("helper").classList.add("on");
  }
  function thinking(on) { tellWinston({ to: "think", on }); if (!on) helper(false); }

  function make(tag, props = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) key in node ? node[key] = value : node.setAttribute(key, value);
    node.append(...children.filter(child => child != null && child !== ""));
    return node;
  }
  const web = url => { try { return /^https?:$/.test(new URL(url).protocol); } catch { return false; } };
  /** A link that opens in a new tab, or plain text if the address isn't a web page. */
  const link = (text, url) => web(url) ? make("a", { href: url, target: "_blank", rel: "noopener" }, text) : make("span", {}, text);
  /** Which part of a picture to keep when it is trimmed to fit, such as "50% 10%". */
  const crop = (img, { position }) => { if (position) img.style.objectPosition = position; return img; };
  const credit = item => [link(item.credit || item.publisher, item.url), ...(item.licence ? [", ", link(item.licence, item.licenceUrl)] : [])];

  // ---------------------------------------------------------------- evidence
  function evidenceCard(evidence, from, number, id) {
    const card = make("div", { id, className: "evidence", tabIndex: -1, role: "group", "aria-label": `Evidence from source ${number}` },
      make("h2", {}, "What the source says"),
      make("blockquote", {}, ...[].concat(evidence.passage).map(part => make("p", {}, `“${part}”`))),
      evidence.note && make("p", { className: "note" }, evidence.note),
      make("div", { className: "from" }, make("strong", {}, from.publisher), make("p", {}, from.title), from.date && make("p", {}, `Page dated ${from.date}`), web(from.url) ? link("Open the source", from.url) : ""),
      make("button", { type: "button", className: "close", "aria-label": "Close the evidence", onclick: () => closeEvidence() }));
    return card;
  }

  /** Puts the passage level with its sentence, without running past the end of the answer if it can help it. */
  function place() {
    if (!opened) return;
    const { card, sentence } = opened, reading = card.closest(".reading");
    card.style.top = reading.style.minHeight = "";
    if (!beside.matches) return;
    const box = reading.getBoundingClientRect(), line = sentence.getBoundingClientRect(), words = sentence.querySelector(".words").getClientRects()[0];
    const wanted = line.top - box.top - 12, lowest = Math.max(box.height - card.offsetHeight, 18);
    const top = Math.min(wanted, lowest);
    card.style.top = `${top}px`;
    reading.style.minHeight = `${top + card.offsetHeight}px`;      // a long passage moves the media down, never the words
    card.style.setProperty("--at", `${Math.min(line.top - box.top - top + 16, card.offsetHeight - 20)}px`);
    card.style.setProperty("--reach", `${Math.max(card.getBoundingClientRect().left - words.right - 6, 0)}px`);
  }

  function openEvidence(marker, sentence, build) {
    if (opened?.marker === marker) return closeEvidence();
    const before = marker.getBoundingClientRect().top, scroll = opened ? opened.scroll : scrollY;
    if (opened) closeEvidence(false);
    const card = build();
    sentence.after(card);
    sentence.classList.add("cited");
    marker.setAttribute("aria-expanded", "true");
    marker.setAttribute("aria-controls", card.id);
    sentence.closest(".reading").classList.add("has-evidence");
    opened = { marker, sentence, card, scroll };
    place();
    // Closing a passage higher up can move this sentence. Put it back under his eyes first.
    scrollBy({ top: marker.getBoundingClientRect().top - before, behavior: "instant" });
    if (!beside.matches) opened.scroll = scrollY;
    card.focus({ preventScroll: true });
    card.scrollIntoView({ block: "nearest", behavior: "instant" });
    if (marker.getBoundingClientRect().top < 0) sentence.scrollIntoView({ block: "start", behavior: "instant" });
    opened.settled = scrollY;
  }

  function closeEvidence(focus = true) {
    if (!opened) return;
    const { marker, sentence, card, scroll, settled } = opened, now = scrollY;
    opened = null;
    card.remove();
    sentence.classList.remove("cited");
    marker.setAttribute("aria-expanded", "false");
    marker.removeAttribute("aria-controls");
    const reading = sentence.closest(".reading");
    reading.classList.remove("has-evidence");
    reading.style.minHeight = "";
    if (!focus) return;
    const line = marker.getBoundingClientRect(), seen = line.top >= 0 && line.bottom <= $("ask").getBoundingClientRect().top;
    if (Math.abs(now - settled) < 2 || !seen) scrollTo({ top: scroll, behavior: "instant" });
    marker.focus({ preventScroll: true });
  }

  // ---------------------------------------------------------------- answer
  /** At a glance: each figure has its own source, opened the same way as a sentence's. */
  function drawFacts(result, numbers) {
    const facts = (result.facts || []).filter(fact => result.sources[fact.evidence?.source]).slice(0, 4);
    return facts.length ? make("div", { className: "facts", role: "group", "aria-label": "At a glance" }, ...facts.map((fact, n) => {
      const from = result.sources[fact.evidence.source], number = numbers.get(fact.evidence.source);
      const marker = make("button", { type: "button", className: "marker", "aria-expanded": "false", "aria-label": `Source ${number}, ${from.publisher}: show the evidence for ${fact.value}` }, String(number));
      const tile = make("div", { className: "sentence fact" }, make("span", { className: "words" }, make("strong", {}, fact.value), make("span", { className: "label" }, fact.label), marker));
      marker.onclick = () => openEvidence(marker, tile, () => evidenceCard(fact.evidence, from, number, `evidence-fact-${n}`));
      return tile;
    })) : "";
  }

  function drawPanel(result, chapter, numbers) {
    const panel = make("div", { className: "panel", id: `panel-${chapter.id}` });
    chapter.sentences.forEach((item, n) => {
      const from = item.evidence && result.sources[item.evidence.source];
      const words = make("span", { className: "words" }, item.text), sentence = make("div", { className: "sentence" }, words);
      if (from) {
        const number = numbers.get(item.evidence.source);
        const marker = make("button", { type: "button", className: "marker", "aria-expanded": "false", "aria-label": `Source ${number}, ${from.publisher}: show the evidence` }, String(number));
        marker.onclick = () => openEvidence(marker, sentence, () => evidenceCard(item.evidence, from, number, `evidence-${chapter.id}-${n}`));
        // Kept with the last word, so the marker never starts a line alone.
        const cut = item.text.trimEnd().lastIndexOf(" ") + 1;
        words.replaceChildren(item.text.slice(0, cut), make("span", { className: "last" }, item.text.slice(cut), marker));
      }
      panel.append(sentence);
    });
    if (chapter.open) panel.append(make("p", { className: "open" }, make("strong", {}, "Still open: "), chapter.open));
    return panel;
  }

  function drawSources(result, chapter, numbers) {
    const used = [...new Set(chapter.sentences.filter(s => s.evidence && result.sources[s.evidence.source]).map(s => s.evidence.source))];
    return used.length ? [make("h2", {}, used.length === 1 ? "Source" : "Sources"), make("ul", {}, ...used.map(key => {
      const { publisher, title, url, date } = result.sources[key];
      return make("li", {}, make("strong", {}, String(numbers.get(key))), make("div", {}, link(publisher, url), make("small", {}, title), date && make("small", {}, date)));
    }))] : [];
  }

  function drawMedia(items) {
    const kinds = { video: "Video", short: "Short", image: "Image", article: "Article" };
    const shown = (items || []).filter(item => kinds[item.type] && (item.file || web(item.url)));
    if (!shown.length) return null;
    return make("section", { className: "media", "aria-labelledby": "mediaTitle" }, make("h2", { id: "mediaTitle" }, "Related media"), make("ul", { role: "list" }, ...shown.map(item => {
      const playable = item.type === "video" || item.type === "short";
      // YouTube refuses to play inside a page opened straight from a folder, so there it gets a link instead.
      const embeds = item.type !== "article" && (item.file || (playable && /^[\w-]{11}$/.test(item.youtube || "") && location.protocol !== "file:"));
      const picture = item.thumbnail ? crop(make("img", { src: item.thumbnail, alt: "", loading: "lazy" }), item) : null;
      const site = item.site || item.publisher;
      const verb = playable ? "Watch on" : item.type === "image" ? "See it on" : "Read on";
      const tile = embeds
        ? make("button", { type: "button", className: "tile", "aria-label": `${playable ? "Play" : "Enlarge"}: ${item.title}`, onclick: () => view(item) }, picture, playable ? make("span", { className: "play" }) : "")
        : make("a", { className: "tile", href: item.url, target: "_blank", rel: "noopener", tabIndex: -1, "aria-hidden": "true" }, picture || site);
      return make("li", {}, tile, make("h3", {}, item.title),
        make("p", {}, [kinds[item.type], item.duration, item.publisher].filter(Boolean).join(", ")),
        embeds ? "" : make("a", { href: item.url, target: "_blank", rel: "noopener", "aria-label": `${verb} ${site}: ${item.title}` }, `${verb} ${site}`));
    })));
  }

  function view(item) {
    $("stage").replaceChildren(item.type === "image" ? make("img", { src: item.file, alt: item.alt || item.title })
      : item.file ? make("video", { src: item.file, controls: true, autoplay: true, poster: item.thumbnail || "" })
      : make("iframe", { src: `https://www.youtube-nocookie.com/embed/${item.youtube}?autoplay=1`, title: item.title, allow: "autoplay; encrypted-media; fullscreen", referrerPolicy: "strict-origin-when-cross-origin" }));
    $("viewerTitle").textContent = item.title;
    $("viewerCredit").replaceChildren(item.publisher, ...(item.licence ? [", ", link(item.licence, item.licenceUrl)] : []), ...(web(item.url) ? [". ", link("Open the original page", item.url)] : []));
    $("viewer").showModal();
  }
  $("viewerClose").onclick = () => $("viewer").close();
  $("viewer").onclose = () => $("stage").replaceChildren();      // also stops the sound

  function draw() {
    const turn = turns[at], { result } = turn, { image, chapters } = result;
    opened = null;
    const numbers = new Map();
    [...chapters.flatMap(c => c.sentences), ...(result.facts || [])].forEach(s => { const key = s.evidence?.source; if (result.sources[key] && !numbers.has(key)) numbers.set(key, numbers.size + 1); });

    const panels = chapters.map(chapter => drawPanel(result, chapter, numbers));
    const sources = make("aside", { className: "sources", "aria-label": "Sources" });
    const tabs = chapters.length < 2 ? [] : chapters.map(chapter =>
      make("button", { type: "button", role: "tab", id: `tab-${chapter.id}`, "aria-controls": `panel-${chapter.id}`, "data-title": chapter.title }, chapter.title));

    function choose(n, focus) {
      closeEvidence(false);
      turn.chapter = n;
      panels.forEach((panel, i) => { panel.classList.toggle("on", i === n); panel.inert = i !== n; });
      tabs.forEach((tab, i) => { tab.setAttribute("aria-selected", i === n); tab.tabIndex = i === n ? 0 : -1; });
      sources.replaceChildren(...drawSources(result, chapters[n], numbers));
      if (focus) tabs[n].focus();
    }
    tabs.forEach((tab, n) => {
      panels[n].setAttribute("role", "tabpanel");
      panels[n].setAttribute("aria-labelledby", tab.id);
      tab.onclick = () => choose(n);
      tab.onkeydown = event => {
        const to = { ArrowRight: n + 1, ArrowLeft: n - 1, Home: 0, End: tabs.length - 1 }[event.key];
        if (to === undefined) return;
        event.preventDefault();
        choose((to + tabs.length) % tabs.length, true);
      };
    });

    const subject = image ? make("figure", { className: "subject" }, crop(make("img", { src: image.src, alt: image.alt }), image),
      make("figcaption", {}, image.caption, make("small", {}, "Photo: ", ...credit(image)))) : null;
    const reading = make("div", { className: image ? "reading" : "reading plain" },
      make("div", { className: "answer" }, drawFacts(result, numbers), tabs.length ? make("div", { className: "chapters", role: "tablist", "aria-label": "Chapters" }, ...tabs) : "", make("div", { className: "panels" }, ...panels)), subject, sources);
    $("room").replaceChildren(...(image ? [make("img", { src: image.src, alt: "" })] : []));       // the subject lights the room
    $("answer").replaceChildren(...[reading, drawMedia(result.media)].filter(Boolean));
    choose(turn.chapter);

    $("question").textContent = result.question;
    document.title = `${result.question} Winston Lookup`;
    $("back").hidden = at === 0;
    if (at) $("back").textContent = `Back to “${turns[at - 1].result.question}”`;
    document.querySelector("label[for=followup]").textContent = "Ask a follow-up";
    $("suggestions").replaceChildren(...source.suggestions(result).map(text => make("button", { type: "button", onclick: () => ask(text) }, text)));
    $("reply").textContent = "";
  }

  // ---------------------------------------------------------------- turns
  async function ask(question) {
    question = question.trim();
    if (!question) return $("followup").focus();
    const mine = ++asking;
    const slow = setTimeout(() => { $("reply").textContent = "Looking it up…"; helper(true); }, 300);
    thinking(true);
    const longer = setTimeout(() => { $("reply").textContent = "Searching the web and checking the sources. This can take up to a minute."; }, 6000);
    if (at < 0) $("question").textContent = question;
    let answer;
    try { answer = await source.ask(question, turns[at]?.result); }
    catch { answer = { message: "I couldn't look that up just now. Please try again." }; }
    clearTimeout(slow);
    clearTimeout(longer);
    if (mine !== asking) return;             // he has asked something else, or gone back
    thinking(false);
    if (!answer.result) { $("reply").textContent = answer.message; return; }
    const first = at < 0;
    if (!first) turns[at].scroll = scrollY;
    turns.splice(at + 1, Infinity, { result: answer.result, chapter: 0, scroll: 0 });
    at++;
    $("followup").value = "";
    draw();
    $("answer").classList.remove("fresh");
    void $("answer").offsetWidth;            // so the second answer arrives like the first
    $("answer").classList.add("fresh");
    if (first) return;
    scrollTo({ top: 0, behavior: "instant" });
    $("question").focus({ preventScroll: true });
  }
  $("back").onclick = () => {
    asking++;
    thinking(false);
    at--;
    $("answer").classList.remove("fresh");   // he has read this one
    draw();
    scrollTo({ top: turns[at].scroll, behavior: "instant" });
    $("question").focus({ preventScroll: true });
  };
  $("ask").onsubmit = event => { event.preventDefault(); ask($("followup").value); };
  $("followup").oninput = () => { $("reply").textContent = ""; };
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && opened && !$("viewer").open) closeEvidence();
  });
  addEventListener("resize", place);
  beside.addEventListener("change", place);
  document.fonts?.ready.then(place);
  new ResizeObserver(([entry]) => document.documentElement.style.setProperty("--bar", `${entry.target.offsetHeight}px`)).observe($("ask"));

  $("label").textContent = source.label;
  $("label").hidden = !source.label;
  if (source.opening) ask(source.opening);
  else {
    $("question").textContent = "What would you like to know?";
    document.querySelector("label[for=followup]").textContent = "Your question";
    $("suggestions").replaceChildren(...(source.examples || []).map(text => make("button", { type: "button", onclick: () => ask(text) }, text)));
    $("followup").focus();
  }
})();
