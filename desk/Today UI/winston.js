// Winston in 3D, mostly still. gestures.js decides what he does and why; this moves him. Nothing is drawn while he holds still.
// Everything it needs is on this PC. Without 3D, the picture stays.
import * as THREE from 'three';
import { GLTFLoader } from '../assets/three/GLTFLoader.js';
import { Director, MOVES } from './gestures.js';

const box = document.querySelector('.winston'), canvas = box.querySelector('canvas');
const calm = matchMedia('(prefers-reduced-motion: reduce)');
const FADE = 0.45, HURRY = 1.5;            // seconds between two movements; how much faster he comes out of a pose
let mixer, actions = {}, current, how = 'rest', running = false, last = 0, until = 0;

const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(27, 1, 0.01, 20);
const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true });
renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 1.5));
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.15;
scene.add(new THREE.HemisphereLight(0xfff4df, 0x5d4736, 2.4));
for (const [colour, strength, ...at] of [[0xffe0b2, 3.2, 3.5, 5.5, 4.5], [0xdce8ff, 1.55, -4, 2.5, 3], [0xffc97d, 2, 1.5, 3, -4]]) {
  const light = new THREE.DirectionalLight(colour, strength);
  light.position.set(...at);
  scene.add(light);
}

const render = () => renderer.render(scene, camera);
function frame(now) {
  mixer.update(Math.max(0, Math.min((now - last) / 1000, 0.1)));      // a first frame can be older than its start, and time going back would end the movement
  last = now;
  render();
  if (current.time >= until - 1e-3) { arrived(); return; }
  requestAnimationFrame(frame);
}
/** He is where this movement takes him: in the pose, or at its end. */
function arrived() {
  running = false;
  current.paused = true;
  if (how === 'once' || how === 'finish') director.finished();
}
/** Straight to where a movement ends, for when nobody can see it or he has asked Windows for less movement. */
function pose(action, at) {
  mixer.stopAllAction();
  action.reset().play();
  action.time = at;
  mixer.update(0);
  action.paused = true;
  running = false;
  render();
}
/** Carries out what the director wants. */
function act(name, way) {
  const next = actions[name], move = MOVES[name];
  if (!next) return;
  const before = current, end = next.getClip().duration;
  current = next;
  how = way;
  until = way === 'hold' ? move.hold : way === 'rest' ? FADE + 0.05 : end;
  if (calm.matches || document.hidden) {
    // A held pose still says what he is doing, so it is shown without the movement. A moment has nothing left to say.
    pose(way === 'hold' ? next : actions.still, way === 'hold' ? move.hold : 0);
    if (way === 'once' || way === 'finish') queueMicrotask(() => { if (current === next && how === way) director.finished(); });
    return;
  }
  if (way === 'finish') { next.paused = false; next.timeScale = HURRY; }        // carries on from the pose he holds
  else {
    if (before && before !== next) before.paused = true;                        // an old movement fades from where it was
    next.reset().setLoop(THREE.LoopOnce, 1).setEffectiveWeight(1).play();
    next.clampWhenFinished = true;
    next.timeScale = 1;
    if (before && before !== next) before.crossFadeTo(next, FADE, false);
  }
  if (!running) { running = true; last = performance.now(); requestAnimationFrame(frame); }
}
const director = new Director((name, way) => act(name, way));
const early = [];                                    // asked for before the model was there
function resize() {
  const { width, height } = box.getBoundingClientRect();
  if (!width || !height) return;
  renderer.setSize(width, height, false);
  camera.aspect = width / height;
  camera.position.z = Math.max(4.5, 3.15 / camera.aspect);      // head and waistcoat, as in the walkthrough
  camera.updateProjectionMatrix();
  render();
}

function hear({ to, about, on }) {
  if (to === 'still') director.forget();
  else if (on !== undefined) director.state(to, on);
  else director.moment(to, about);
}
document.addEventListener('winston:mood', ({ detail }) => { if (mixer) hear(detail); else early.push(detail); });
document.addEventListener('visibilitychange', () => {        // he is not caught halfway through something when the page comes back
  if (document.hidden && mixer && running) act(current === actions.still ? 'still' : Object.keys(actions).find(n => actions[n] === current), how);
});

new GLTFLoader().load(new URL('../assets/Winston_animated_v2.glb', import.meta.url).href, gltf => {
  const model = gltf.scene, bounds = new THREE.Box3().setFromObject(model), height = 2.55;
  model.scale.multiplyScalar(height / Math.max(bounds.getSize(new THREE.Vector3()).y, 0.001));
  model.position.sub(bounds.setFromObject(model).getCenter(new THREE.Vector3()));
  model.position.y += height * 0.49;
  model.position.x += 0.155;      // the hidden tea cup puts his middle off to one side
  scene.add(model);
  camera.position.set(0, height * 0.6, 4.5);
  camera.lookAt(0, height * 0.6, 0);
  mixer = new THREE.AnimationMixer(model);
  for (const [name, { clip }] of Object.entries(MOVES)) {
    const found = gltf.animations.find(a => a.name === clip);
    if (found) actions[name] = mixer.clipAction(found);
  }
  current = actions.still;
  pose(current, 0);
  resize();
  (window.winstonMoods || early).splice(0).forEach(hear);
  window.winstonMoods = null;
  new ResizeObserver(resize).observe(box);
  box.classList.add('ready');
}, undefined, error => console.warn('3D Winston could not load, so the picture stays.', error));
