// The moment Winston looks at him: a sparse mesh of glowing points over his face in the preview, corner brackets
// around it, and a small readout. It is for show. The real recognition is OpenCV on Winston (one 128-number
// template); the mesh only follows the face box the preview reports, so he can see Winston looking.
//
// FaceMesh.attach(feed, image)         once; draws on a canvas over the preview image
// FaceMesh.show(box, phase)            box = [x, y, w, h] as shares of the frame, or null for the middle
// FaceMesh.phase("found" | "learning" | "checking" | "known")
// FaceMesh.freeze()                    keeps the last frame under the mesh while the camera is busy
// FaceMesh.hide()
//
// Nothing loops: the points light up once when the face is found, and that is the only motion.
const FaceMesh = (() => {
  "use strict";
  // Landmarks as shares of the face box (0..1 across and down), roughly where a face's features sit.
  const POINTS = [
    [0.50, 0.05], [0.18, 0.22], [0.82, 0.22], [0.22, 0.33], [0.78, 0.33], [0.40, 0.31], [0.60, 0.31],
    [0.25, 0.42], [0.75, 0.42], [0.34, 0.42], [0.66, 0.42], [0.42, 0.43], [0.58, 0.43], [0.50, 0.45],
    [0.50, 0.62], [0.42, 0.64], [0.58, 0.64], [0.14, 0.52], [0.86, 0.52], [0.20, 0.70], [0.80, 0.70],
    [0.36, 0.76], [0.64, 0.76], [0.50, 0.73], [0.50, 0.82], [0.30, 0.88], [0.70, 0.88], [0.50, 0.97],
  ];
  const EDGES = [
    [0, 1], [0, 2], [0, 5], [0, 6], [1, 3], [2, 4], [3, 5], [4, 6], [5, 6], [3, 7], [4, 8], [5, 11], [6, 12],
    [7, 9], [9, 11], [8, 10], [10, 12], [11, 13], [12, 13], [5, 13], [6, 13], [9, 13], [10, 13], [13, 14],
    [14, 15], [14, 16], [15, 16], [11, 15], [12, 16], [7, 17], [8, 18], [1, 17], [2, 18], [3, 17], [4, 18],
    [17, 19], [18, 20], [17, 15], [18, 16], [19, 15], [20, 16], [15, 21], [16, 22], [19, 21], [20, 22],
    [21, 23], [22, 23], [14, 23], [21, 24], [22, 24], [23, 24], [19, 25], [20, 26], [21, 25], [22, 26],
    [24, 25], [24, 26], [25, 27], [26, 27], [24, 27], [7, 15], [8, 16],
  ];
  const COLOUR = { found: [158, 204, 228], learning: [190, 224, 255], checking: [190, 224, 255], known: [164, 214, 152] };
  const WORDS = { found: ["Face in view", "visual guide"], learning: ["Learning your face", "one template, 128 numbers"],
                  checking: ["One fresh check", "comparing"], known: ["It’s you", "saved on Winston"] };
  const APPEAR = 1100;          // ms for the points to light up, once

  let feed, image, canvas, ctx, readout, box = null, phase = "found", shownAt = 0, frozen = null, raf = 0, watcher;

  function attach(feedNode, imageNode) {
    feed = feedNode; image = imageNode;
    canvas = document.createElement("canvas");
    canvas.className = "mesh";
    canvas.setAttribute("aria-hidden", "true");
    readout = document.createElement("div");
    readout.className = "readout";
    readout.hidden = true;
    feed.insertBefore(canvas, image.nextSibling);
    feed.append(readout);
    watcher = new ResizeObserver(() => { fit(); paint(); });
    watcher.observe(feed);
    fit();
  }

  function fit() {
    const dpr = window.devicePixelRatio || 1;
    const w = feed.clientWidth, h = feed.clientHeight;
    if (!w || !h) return;
    canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
    canvas.style.width = w + "px"; canvas.style.height = h + "px";
    ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  /** The uncropped image bounds inside the preview's object-fit: cover viewport. */
  function frame() {
    const f = feed.getBoundingClientRect();
    const r = image && !image.hidden && image.clientWidth ? image.getBoundingClientRect() : f;
    const width = frozen ? frozen.width : image.naturalWidth;
    const height = frozen ? frozen.height : image.naturalHeight;
    if (!width || !height) return { x: r.left - f.left, y: r.top - f.top, w: r.width, h: r.height };
    const scale = Math.max(r.width / width, r.height / height);
    const w = width * scale, h = height * scale;
    return { x: r.left - f.left + (r.width - w) / 2, y: r.top - f.top, w, h };
  }

  function faceRect() {
    const fr = frame();
    const b = box || [0.30, 0.22, 0.40, 0.46];
    return { x: fr.x + (1 - b[0] - b[2]) * fr.w, y: fr.y + b[1] * fr.h, w: b[2] * fr.w, h: b[3] * fr.h };
  }

  function show(where, how = "found", words) {
    const fresh = !shownAt;
    box = Array.isArray(where) && where.length === 4 ? where : null;
    if (fresh) shownAt = performance.now();
    canvas.hidden = false;
    phaseTo(how, words);
    if (fresh) animate(); else paint();
  }

  function phaseTo(how, words) {
    if (!(how in COLOUR)) return;
    phase = how;
    if (!shownAt) { shownAt = performance.now(); canvas.hidden = false; animate(); }
    const [a, b] = words || WORDS[how];
    readout.replaceChildren(Object.assign(document.createElement("b"), { textContent: a }),
                            Object.assign(document.createElement("span"), { textContent: b }));
    readout.hidden = false;
    readout.dataset.phase = how;
    paint();
  }

  /** Keeps the last frame on the canvas, mirrored like the image, so the mesh stays on a face while the camera is busy. */
  function freeze() {
    if (!image || image.hidden || !image.naturalWidth) return;
    const fr = frame();
    frozen = { width: image.naturalWidth, height: image.naturalHeight, img: image };
    try {
      const keep = document.createElement("canvas");
      keep.width = Math.max(1, Math.round(fr.w)); keep.height = Math.max(1, Math.round(fr.h));
      const k = keep.getContext("2d");
      k.translate(keep.width, 0); k.scale(-1, 1);
      k.drawImage(image, 0, 0, keep.width, keep.height);
      frozen.img = keep;
    } catch { frozen = null; }     // a frame from another origin can be drawn but not copied; then the mesh stands alone
    paint();
  }

  function hide() {
    cancelAnimationFrame(raf); raf = 0;
    shownAt = 0; frozen = null; box = null;
    if (canvas) { canvas.hidden = true; ctx && ctx.clearRect(0, 0, canvas.width, canvas.height); }
    if (readout) readout.hidden = true;
  }

  function animate() {
    cancelAnimationFrame(raf);
    const step = () => {
      paint();
      if (performance.now() - shownAt < APPEAR + 200) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
  }

  function paint() {
    if (!ctx || canvas.hidden) return;
    const W = feed.clientWidth, H = feed.clientHeight;
    ctx.clearRect(0, 0, W, H);
    if (frozen) {
      const fr = frame();
      ctx.globalAlpha = 1;
      ctx.drawImage(frozen.img, fr.x, fr.y, fr.w, fr.h);
      ctx.fillStyle = "rgba(20, 30, 38, 0.35)";
      ctx.fillRect(0, 0, W, H);
    }
    const t = Math.min(1, (performance.now() - shownAt) / APPEAR);
    const r = faceRect();
    const [cr, cg, cb] = COLOUR[phase];
    const pts = POINTS.map(([px, py]) => [r.x + px * r.w, r.y + py * r.h]);
    const lit = i => Math.min(1, Math.max(0, (t * (POINTS.length + 6) - i) / 6));   // each point, in turn

    // the brackets
    const pad = Math.max(10, r.w * 0.12), arm = Math.max(12, r.w * 0.16);
    ctx.lineWidth = 2; ctx.lineCap = "round";
    ctx.strokeStyle = `rgba(245, 236, 220, ${0.75 * t})`;
    for (const [sx, sy] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) {
      const x = sx < 0 ? r.x - pad : r.x + r.w + pad, y = sy < 0 ? r.y - pad : r.y + r.h + pad;
      ctx.beginPath(); ctx.moveTo(x - sx * arm, y); ctx.lineTo(x, y); ctx.lineTo(x, y - sy * arm); ctx.stroke();
    }
    // the lines
    ctx.lineWidth = 1;
    for (const [a, b] of EDGES) {
      const k = Math.min(lit(a), lit(b));
      if (k <= 0) continue;
      ctx.strokeStyle = `rgba(${cr}, ${cg}, ${cb}, ${0.55 * k})`;
      ctx.beginPath(); ctx.moveTo(...pts[a]); ctx.lineTo(...pts[b]); ctx.stroke();
    }
    // the points, with a soft glow
    pts.forEach(([x, y], i) => {
      const k = lit(i);
      if (k <= 0) return;
      const glow = ctx.createRadialGradient(x, y, 0, x, y, 9);
      glow.addColorStop(0, `rgba(${cr}, ${cg}, ${cb}, ${0.55 * k})`);
      glow.addColorStop(1, `rgba(${cr}, ${cg}, ${cb}, 0)`);
      ctx.fillStyle = glow; ctx.beginPath(); ctx.arc(x, y, 9, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = `rgba(255, 255, 255, ${0.95 * k})`; ctx.beginPath(); ctx.arc(x, y, 2.2, 0, Math.PI * 2); ctx.fill();
    });
  }

  return { attach, show, phase: phaseTo, freeze, hide, POINTS, EDGES };
})();
if (typeof module !== "undefined") module.exports = FaceMesh;
