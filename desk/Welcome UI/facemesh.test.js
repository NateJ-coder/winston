const test = require("node:test");
const assert = require("node:assert/strict");
const FaceMesh = require("./facemesh.js");

function preview(t) {
  const saved = new Map();
  function setGlobal(name, value) {
    saved.set(name, Object.getOwnPropertyDescriptor(globalThis, name));
    Object.defineProperty(globalThis, name, { configurable: true, writable: true, value });
  }
  t.after(() => {
    FaceMesh.hide();
    for (const [name, descriptor] of saved) {
      if (descriptor) Object.defineProperty(globalThis, name, descriptor);
      else delete globalThis[name];
    }
  });

  let now = 100;
  const arcs = [];
  const context = {
    setTransform() {}, clearRect() {}, drawImage() {}, fillRect() {}, beginPath() {},
    moveTo() {}, lineTo() {}, stroke() {}, fill() {}, translate() {}, scale() {},
    arc(x, y) { arcs.push([x, y]); },
    createRadialGradient() { return { addColorStop() {} }; },
  };
  const makeNode = tag => ({
    tag, style: {}, dataset: {}, hidden: false,
    setAttribute() {}, replaceChildren() {},
    getContext() { return context; },
  });
  const image = {
    tag: "img", hidden: false, clientWidth: 380, naturalWidth: 640, naturalHeight: 480,
    getBoundingClientRect() { return { left: 0, top: 0, width: 380, height: 560 }; },
  };
  const feed = {
    clientWidth: 380, clientHeight: 560, children: [image],
    getBoundingClientRect() { return { left: 0, top: 0, width: this.clientWidth, height: this.clientHeight }; },
    prepend(node) { this.children.unshift(node); },
    append(node) { this.children.push(node); },
    insertBefore(node, before) {
      const index = this.children.indexOf(before);
      this.children.splice(index < 0 ? this.children.length : index, 0, node);
    },
  };
  Object.defineProperty(image, "nextSibling", {
    get() { return feed.children[feed.children.indexOf(image) + 1] || null; },
  });
  let resize;
  setGlobal("window", { devicePixelRatio: 1 });
  setGlobal("performance", { now: () => now });
  setGlobal("requestAnimationFrame", () => 1);
  setGlobal("cancelAnimationFrame", () => {});
  setGlobal("ResizeObserver", class {
    constructor(callback) { resize = callback; }
    observe() {}
  });
  setGlobal("document", { createElement: makeNode });
  FaceMesh.attach(feed, image);
  return {
    feed, image, arcs,
    show() {
      FaceMesh.show([0.3, 0.2, 0.2, 0.5]);
      now = 1400;
      arcs.length = 0;
      FaceMesh.show([0.3, 0.2, 0.2, 0.5]);
    },
    resize() { arcs.length = 0; resize(); },
  };
}

function near(actual, expected) {
  assert.ok(Math.abs(actual - expected) < 0.01, `${actual} should be ${expected}`);
}

test("the mesh is drawn above the camera image", t => {
  const { feed, image } = preview(t);
  assert.ok(feed.children.indexOf(image) < feed.children.findIndex(node => node.className === "mesh"));
});

test("mesh follows the mirrored, cropped frame before and after freezing and resizing", t => {
  const p = preview(t);
  p.show();
  near(p.arcs[0][0], 264.6666667);
  near(p.arcs[0][1], 126);
  FaceMesh.freeze();
  p.image.hidden = true;
  p.image.naturalWidth = p.image.naturalHeight = 0;
  p.arcs.length = 0;
  FaceMesh.phase("checking");
  near(p.arcs[0][0], 264.6666667);
  near(p.arcs[0][1], 126);
  p.feed.clientWidth = 304;
  p.feed.clientHeight = 448;
  p.resize();
  near(p.arcs[0][0], 211.7333333);
  near(p.arcs[0][1], 100.8);
});
