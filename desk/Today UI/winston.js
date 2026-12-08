// Winston in 3D, mostly still. He moves once when something changes, then rests, and nothing is drawn while he rests.
// Uses the same model and lights as ../Old UI/winston-3d.js. Without internet or 3D, the picture stays.
import * as THREE from 'three';
import { GLTFLoader } from 'https://cdn.jsdelivr.net/npm/three@0.169.0/examples/jsm/loaders/GLTFLoader.js';

const CLIPS = { present: 'Winston_02_Present_Information', tea: 'Winston_03_Tea_Sip', think: 'Winston_05_Thinking', greet: 'Winston_06_Courteous_Greeting', still: 'Winston_01_Idle_Levitation' };
const box = document.querySelector('.winston'), canvas = box.querySelector('canvas');
const calm = matchMedia('(prefers-reduced-motion: reduce)');
let mixer, actions = {}, current, mood = 'still', running = false, last = 0, restAt = 0;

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
  if (now >= restAt) { running = false; render(); return; }
  mixer.update(Math.min((now - last) / 1000, 0.05));
  last = now;
  render();
  requestAnimationFrame(frame);
}
/** Plays a movement once, then eases back to standing still. */
function play(name) {
  const next = actions[name];
  if (!next) return;
  const fade = current ? 0.5 : 0;
  next.reset().setLoop(THREE.LoopOnce, 1).play();
  next.clampWhenFinished = true;
  next.timeScale = 1;
  if (current && current !== next) current.crossFadeTo(next, fade, false);
  current = next;
  if (calm.matches) { mixer.update(0.6); render(); return; }
  restAt = name === 'still' ? performance.now() + 700 : Infinity;      // other movements end with 'finished'
  if (!running) { running = true; last = performance.now(); requestAnimationFrame(frame); }
}
function resize() {
  const { width, height } = box.getBoundingClientRect();
  if (!width || !height) return;
  renderer.setSize(width, height, false);
  camera.aspect = width / height;
  camera.position.z = Math.max(4.5, 3.15 / camera.aspect);      // head and waistcoat, as in the walkthrough
  camera.updateProjectionMatrix();
  render();
}

document.addEventListener('winston:mood', ({ detail }) => {
  if (detail === mood) return;
  mood = detail;
  if (mixer) play(calm.matches ? 'still' : mood);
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
  for (const [name, clip] of Object.entries(CLIPS)) {
    const found = gltf.animations.find(a => a.name === clip);
    if (found) actions[name] = mixer.clipAction(found);
  }
  mixer.addEventListener('finished', ({ action }) => { if (action === current && action !== actions.still) play('still'); });
  play(calm.matches ? 'still' : 'greet');
  resize();
  new ResizeObserver(resize).observe(box);
  box.classList.add('ready');
}, undefined, error => console.warn('3D Winston could not load, so the picture stays.', error));
