// The casing designer: shapes, colours and extras, drawn as a simple front view.
// To add a shape, colour or extra, add it to the lists below. The page builds its buttons from them.
const Casing = (() => {
  const COLOURS = [
    ["Black", "#1f1f21"], ["White", "#f7f6f2"], ["Cream", "#eadcc6"], ["Espresso", "#39271f"], ["Walnut", "#7a4b2a"],
    ["Brass", "#b8893f"], ["Navy", "#22385c"], ["Bottle green", "#25513f"], ["Burgundy", "#7a2633"], ["Sky blue", "#7fb0cc"],
  ];
  const IN_STOCK = ["Black", "White"];        // add each colour here when its filament arrives
  const PARTS = { main: "Main", second: "Second", base: "Base", details: "Details", banner: "Banner" };
  const EXTRAS = { banner: "Name banner", bowtie: "Bow tie", moustache: "Moustache", stripes: "Stripes", tray: "Pen tray" };
  const START = {
    shape: "butler", finish: "Matt", extras: ["bowtie", "moustache"], text: "Winston",
    colours: { main: "#eadcc6", second: "#39271f", base: "#7a4b2a", details: "#b8893f", banner: "#7a2633" },
  };

  // ------------------------------------------------------------ drawing
  // c(part) gives the fill and marks the area, so clicking it in the picture selects that colour.
  const face = (x, y, w, h, r) => `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" fill="#1d1714"/>
    <g fill="#ffe9b8"><ellipse cx="${x + w * .33}" cy="${y + h * .45}" rx="9" ry="17"/><ellipse cx="${x + w * .67}" cy="${y + h * .45}" rx="9" ry="17"/></g>`;

  const SHAPES = {
    butler: {
      name: "Butler", moustache: [200, 154, 1], bowtie: [200, 224, 1], banner: 352, stripes: [108, 222, 184, 160],
      outline: '<path d="M126 238Q200 196 274 238L294 384H106Z"/>',
      draw: c => `<ellipse cx="200" cy="396" rx="128" ry="20" ${c("base")}/>
        <path d="M128 240Q84 262 88 336Q90 352 104 350L122 290ZM272 240Q316 262 312 336Q310 352 296 350L278 290Z" ${c("second")}/>
        <path d="M126 238Q200 196 274 238L294 384Q200 404 106 384Z" ${c("second")}/>
        <path d="M168 219L200 318L232 219Q200 210 168 219Z" ${c("main")}/>
        <g ${c("details")}><circle cx="200" cy="252" r="5"/><circle cx="200" cy="274" r="5"/><circle cx="200" cy="340" r="7"/><circle cx="200" cy="366" r="7"/></g>
        <rect x="180" y="186" width="40" height="32" fill="#2a211d"/>
        <g ${c("details")}><circle cx="98" cy="116" r="25"/><circle cx="302" cy="116" r="25"/></g>
        <rect x="98" y="34" width="204" height="164" rx="62" ${c("main")}/>${face(122, 58, 156, 116, 42)}`,
    },
    radio: {
      name: "Classic radio", moustache: [200, 190, 1], bowtie: [200, 248, .9], banner: 366, stripes: [66, 40, 268, 344],
      outline: '<path d="M66 384V180Q66 44 200 44T334 180V384Z"/>',
      draw: c => `<rect x="48" y="380" width="304" height="28" rx="8" ${c("base")}/>
        <path d="M66 384V180Q66 44 200 44T334 180V384Z" ${c("main")}/>
        <path d="M92 366V184Q92 70 200 70T308 184V366Z" ${c("second")}/>${face(116, 100, 168, 120, 36)}
        <g fill="none" stroke="#1d1714" stroke-opacity=".6" stroke-width="5" stroke-linecap="round"><path d="M150 264H250M150 280H250M150 296H250M150 312H250M150 328H250"/></g>
        <g ${c("details")}><circle cx="120" cy="296" r="15"/><circle cx="280" cy="296" r="15"/></g>`,
    },
    frame: {
      name: "Desk screen", moustache: [200, 222, 1.15], bowtie: [200, 306, .85], banner: 350, stripes: [36, 84, 328, 236],
      outline: '<rect x="36" y="84" width="328" height="236" rx="34"/>',
      draw: c => `<path d="M160 312H240L256 388H144Z" ${c("base")}/><rect x="92" y="382" width="216" height="24" rx="12" ${c("base")}/>
        <rect x="36" y="84" width="328" height="236" rx="34" ${c("main")}/><rect x="54" y="102" width="292" height="186" rx="24" ${c("second")}/>
        ${face(68, 116, 264, 158, 16)}<g ${c("details")}><circle cx="62" cy="304" r="7"/><circle cx="338" cy="304" r="7"/></g>`,
    },
  };

  const light = hex => [1, 3, 5].reduce((sum, at, n) => sum + parseInt(hex.slice(at, at + 2), 16) * [.299, .587, .114][n], 0) > 150;
  const at = ([x, y, scale]) => `transform="translate(${x} ${y}) scale(${scale})"`;

  function draw(svg, design) {
    const shape = SHAPES[design.shape], has = name => design.extras.includes(name);
    const colour = part => design.colours[part] || design.colours.main;         // a removed colour becomes the main one
    const c = part => `fill="${colour(part)}" data-part="${part}" stroke="#2e2420" stroke-opacity=".28" stroke-width="1.5"`;
    const [sx, sy, sw, sh] = shape.stripes;
    let art = `<defs><clipPath id="casing-body">${shape.outline}</clipPath>
      <linearGradient id="casing-shine" x2="1" y2="1"><stop stop-color="#fff" stop-opacity=".55"/><stop offset=".45" stop-color="#fff" stop-opacity="0"/><stop offset="1" stop-opacity=".2"/></linearGradient></defs>
      <ellipse cx="200" cy="414" rx="170" ry="9" opacity=".12"/>`;
    if (has("tray")) art += `<g><path d="M338 338L346 270L353 271L349 340Z" fill="#22385c"/><path d="M362 340L374 284L381 286L373 342Z" fill="#b96549"/><rect x="326" y="334" width="64" height="74" rx="9" ${c("base")}/></g>`;
    const body = shape.draw(c), screen = body.indexOf('<rect x="' + (design.shape === "butler" ? 98 : design.shape === "radio" ? 116 : 68));
    const stripes = has("stripes") ? `<g clip-path="url(#casing-body)" pointer-events="none" fill="${colour("details")}" opacity=".75">` +
      [.14, .24, .76, .86].map(p => `<rect x="${sx + sw * p - 4}" y="${sy}" width="8" height="${sh}"/>`).join("") + "</g>" : "";
    const shine = design.finish === "Shiny" ? `<g fill="url(#casing-shine)" pointer-events="none">${shape.outline}</g>` : "";
    art += body.slice(0, screen) + stripes + shine + body.slice(screen);        // decoration stays behind the screen
    if (has("moustache")) art += `<path ${at(shape.moustache)} d="M0-5C-10-15-30-11-35 0C-40 7-49 5-52-1C-51 14-32 19-18 13C-9 10-3 6 0 1C3 6 9 10 18 13C32 19 51 14 52-1C49 5 40 7 35 0C30-11 10-15 0-5Z" fill="#f2efea" stroke="#8b827b"/>`;
    if (has("bowtie")) art += `<g ${at(shape.bowtie)} ${c("details")}><path d="M-5-4L-36-18Q-41 0-36 18L-5 5ZM5-4L36-18Q41 0 36 18L5 5Z"/><rect x="-8" y="-8" width="16" height="17" rx="4"/></g>`;
    if (has("banner")) art += `<g transform="translate(200 ${shape.banner})"><g ${c("banner")}><path d="M-132-10H-168L-154 10L-168 30H-118V10ZM132-10H168L154 10L168 30H118V10Z"/><rect x="-134" y="-22" width="268" height="44" rx="4"/></g>
      <text class="banner-words" text-anchor="middle" y="8" font-family="Georgia, serif" font-weight="600" font-size="23" pointer-events="none" fill="${light(colour("banner")) ? "#2e2420" : "#fff"}"></text></g>`;
    art += `<g transform="translate(45 45) rotate(-12) scale(.88)" fill="#8a3f28" font-family="Georgia, serif" font-weight="700" text-anchor="middle" pointer-events="none">
      <circle r="42" fill="none" stroke="#8a3f28" stroke-width="3"/><circle r="36" fill="none" stroke="#8a3f28"/>
      <text y="-9" font-size="15">PRE-</text><text y="7" font-size="15">ORDER</text><text y="24" font-size="13">No. 1</text></g>`;
    svg.innerHTML = art;
    const text = svg.querySelector(".banner-words");
    if (text) text.textContent = design.text;                                   // his words are never treated as code
    if (text && text.getComputedTextLength() > 244) { text.setAttribute("textLength", 244); text.setAttribute("lengthAdjust", "spacingAndGlyphs"); }
  }

  // ------------------------------------------------------------ describing and checking
  const valid = hex => /^#[0-9a-f]{6}$/i.test(hex);
  const colourName = hex => (COLOURS.find(c => c[1] === hex) || ["Own colour"])[0];

  /** Saved answers may be old or damaged, so keep only what this page understands. */
  function clean(saved) {
    const s = saved && typeof saved === "object" ? saved : {}, colours = {};
    for (const part in PARTS) {
      const value = s.colours ? s.colours[part] : START.colours[part];
      if (valid(value)) colours[part] = value.toLowerCase();
    }
    colours.main ||= START.colours.main;
    return {
      shape: Object.hasOwn(SHAPES, s.shape) ? s.shape : START.shape, finish: s.finish === "Shiny" ? "Shiny" : "Matt", colours,
      extras: Array.isArray(s.extras) ? Object.keys(EXTRAS).filter(e => s.extras.includes(e)) : [...START.extras],
      text: typeof s.text === "string" ? s.text.slice(0, 24) : START.text,
    };
  }

  const parts = design => Object.keys(PARTS).filter(p => p !== "banner" || design.extras.includes("banner"));

  /** Colours in this design that still have to be bought. */
  function toBuy(design) {
    const used = new Set(parts(design).map(p => design.colours[p]).filter(Boolean));
    return [...used].filter(hex => !IN_STOCK.includes(colourName(hex))).map(hex => colourName(hex) === "Own colour" ? `your own colour (${hex})` : colourName(hex).toLowerCase());
  }
  const list = words => words.length < 2 ? words.join("") : words.slice(0, -1).join(", ") + " and " + words.at(-1);

  /** Plain words, with colour codes for whoever makes it. */
  function describe(design) {
    const colours = parts(design).filter(p => design.colours[p]).map(p => `${PARTS[p]}: ${colourName(design.colours[p])} (${design.colours[p]})`);
    const extras = design.extras.map(e => EXTRAS[e] + (e === "banner" && design.text.trim() ? ` saying “${design.text.trim()}”` : ""));
    return [`${SHAPES[design.shape].name}, ${design.finish.toLowerCase()}`, colours.join(", "), extras.length ? "With: " + extras.join(", ") : "No extras",
      toBuy(design).length ? "Colours to get: " + list(toBuy(design)) : "All colours are in stock"].join("\n");
  }

  // ------------------------------------------------------------ the page
  /** Builds the controls inside `root` and calls `changed` after every change. */
  function start(root, saved, changed) {
    let design = clean(saved), part = "main";
    const find = name => root.querySelector(`[data-casing=${name}]`), svg = root.querySelector("svg");

    function button(label, pressed, action, className = "") {
      const node = Object.assign(document.createElement("button"), { type: "button", className, textContent: label, onclick: action });
      if (pressed !== null) node.setAttribute("aria-pressed", pressed);
      return node;
    }
    function dot(hex) {
      const node = Object.assign(document.createElement("i"), { className: "dot" });
      node.style.background = hex;
      return node;
    }
    // Redrawing replaces the buttons, so put the keyboard focus back on the same one.
    function fill(name, nodes) {
      const box = find(name), index = [...box.children].indexOf(document.activeElement);
      box.replaceChildren(...nodes);
      if (index >= 0) box.children[Math.min(index, box.children.length - 1)].focus();
    }

    function update(tell = true) {
      if (!parts(design).includes(part)) part = "main";
      draw(svg, design);
      svg.setAttribute("aria-label", "Your design. " + describe(design));
      fill("shapes", Object.entries(SHAPES).map(([key, s]) => button(s.name, design.shape === key, () => { design.shape = key; update(); })));
      fill("finish", ["Matt", "Shiny"].map(f => button(f, design.finish === f, () => { design.finish = f; update(); })));
      fill("extras", Object.entries(EXTRAS).map(([key, name]) => button(name, design.extras.includes(key), () => {
        design.extras = design.extras.includes(key) ? design.extras.filter(e => e !== key) : [...design.extras, key];
        if (key === "banner" && design.extras.includes(key)) { design.colours.banner ||= START.colours.banner; part = "banner"; }
        update();
      })));
      fill("parts", parts(design).map(key => {
        const hex = design.colours[key];
        const node = button((hex ? "" : "+ ") + PARTS[key], part === key, () => { design.colours[key] ||= START.colours[key]; part = key; update(); }, hex ? "" : "add");
        if (hex) node.prepend(dot(hex));
        return node;
      }));
      fill("palette", COLOURS.map(([name, hex]) => {
        const node = button("", design.colours[part] === hex, () => { design.colours[part] = hex; update(); }, "swatch");
        node.style.background = hex;
        node.title = name;
        node.setAttribute("aria-label", `${name} for ${PARTS[part].toLowerCase()}`);
        return node;
      }));
      find("own").value = design.colours[part];
      find("stock").textContent = toBuy(design).length
        ? `I have ${list(IN_STOCK).toLowerCase()} ready to go. I'd need to get ${list(toBuy(design))}, so that will take a little longer.`
        : "Good news: every colour you've picked is ready to go.";
      find("remove").hidden = part === "main" || part === "banner";
      find("remove").textContent = `Remove ${PARTS[part].toLowerCase()} colour`;
      find("words").hidden = !design.extras.includes("banner");
      if (tell) changed();
    }

    find("own").oninput = event => { design.colours[part] = event.target.value; update(); };
    find("remove").onclick = () => { delete design.colours[part]; part = "main"; update(); };
    find("reset").onclick = () => { design = clean(null); part = "main"; find("text").value = design.text; update(); };
    find("text").oninput = event => { design.text = event.target.value; draw(svg, design); changed(); };
    svg.onclick = event => {
      const key = event.target.closest("[data-part]")?.dataset.part;
      if (key) { part = design.colours[key] ? key : "main"; update(); }
    };
    find("text").value = design.text;
    update(false);
    return { value: () => design, describe: () => describe(design), redraw: () => draw(svg, design) };
  }

  return { start };
})();
