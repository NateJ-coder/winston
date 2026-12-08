import * as THREE from 'three';
import { GLTFLoader } from 'https://cdn.jsdelivr.net/npm/three@0.169.0/examples/jsm/loaders/GLTFLoader.js';

const canvas = document.getElementById('winstonCanvas');
const visual = canvas?.closest('.assistant-visual');

if (canvas && visual) {
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(27, 1, 0.01, 20);
  const renderer = new THREE.WebGLRenderer({
    canvas,
    alpha: true,
    antialias: true,
    powerPreference: 'high-performance'
  });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.15;

  scene.add(new THREE.HemisphereLight(0xfff4df, 0x5d4736, 2.4));

  const key = new THREE.DirectionalLight(0xffe0b2, 3.2);
  key.position.set(3.5, 5.5, 4.5);
  scene.add(key);

  const fill = new THREE.DirectionalLight(0xdce8ff, 1.55);
  fill.position.set(-4, 2.5, 3);
  scene.add(fill);

  const rim = new THREE.DirectionalLight(0xffc97d, 2);
  rim.position.set(1.5, 3, -4);
  scene.add(rim);

  let mixer;
  let currentAction;
  let clips = {};
  let teaTimer;
  let currentPage = 'overview';
  let isVisible = true;

  const clipNames = {
    idle: 'Winston_01_Idle_Levitation',
    present: 'Winston_02_Present_Information',
    tea: 'Winston_03_Tea_Sip',
    working: 'Winston_04_Working_Console',
    thinking: 'Winston_05_Thinking',
    greeting: 'Winston_06_Courteous_Greeting'
  };

  const pageStates = {
    overview: 'idle',
    tasks: 'working',
    messages: 'present',
    mail: 'thinking',
    calendar: 'present',
    memory: 'thinking',
    jobs: 'working',
    research: 'present',
    create: 'working'
  };
  const stateLabels = {
    idle: 'Ready',
    present: 'Presenting',
    tea: 'Tea break',
    working: 'Working',
    thinking: 'Thinking',
    greeting: 'Good morning'
  };

  function resize() {
    const { width, height } = visual.getBoundingClientRect();
    if (!width || !height) return;
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
  }

  function play(state, { loop = true, fade = 0.45 } = {}) {
    if (!mixer || !clips[state]) return;
    const next = mixer.clipAction(clips[state]);
    next.reset();
    next.setEffectiveTimeScale(1);
    next.setEffectiveWeight(1);
    next.setLoop(loop ? THREE.LoopRepeat : THREE.LoopOnce, loop ? Infinity : 1);
    next.clampWhenFinished = !loop;
    next.play();
    currentAction?.crossFadeTo(next, fade, false);
    currentAction = next;
    const label = visual.querySelector('.status-bubble > span:nth-child(2)');
    if (label) label.textContent = stateLabels[state] || 'Ready';
  }

  function scheduleTea() {
    clearTimeout(teaTimer);
    teaTimer = window.setTimeout(() => {
      if (currentPage !== 'overview') return;
      play('tea');
      const duration = (clips.tea?.duration || 10) * 1000;
      window.setTimeout(() => {
        if (currentPage === 'overview') play('idle');
        scheduleTea();
      }, duration);
    }, 45000);
  }

  function setPageState(page) {
    currentPage = page;
    if (page === 'overview') {
      play('idle');
      scheduleTea();
    } else {
      clearTimeout(teaTimer);
      play(pageStates[page] || 'thinking');
    }
  }

  const loader = new GLTFLoader();
  loader.load(
    '../assets/Winston_animated_v2.glb',
    (gltf) => {
      const model = gltf.scene;
      const box = new THREE.Box3().setFromObject(model);
      const size = box.getSize(new THREE.Vector3());
      const targetHeight = 2.55;
      const scale = targetHeight / Math.max(size.y, 0.001);
      model.scale.multiplyScalar(scale);

      box.setFromObject(model);
      const center = box.getCenter(new THREE.Vector3());
      model.position.sub(center);
      model.position.y += targetHeight * 0.49;
      model.rotation.y = Math.PI * 0.02;
      scene.add(model);

      camera.position.set(0, targetHeight * 0.53, 6.1);
      camera.lookAt(0, targetHeight * 0.51, 0);

      mixer = new THREE.AnimationMixer(model);
      clips = Object.fromEntries(
        Object.entries(clipNames).map(([state, name]) => [
          state,
          gltf.animations.find((clip) => clip.name === name)
        ]).filter(([, clip]) => clip)
      );

      resize();
      visual.classList.add('has-model');
      play('greeting', { loop: false, fade: 0 });
      const greetingDuration = (clips.greeting?.duration || 6) * 1000;
      window.setTimeout(() => {
        if (currentPage === 'overview') play('idle');
        scheduleTea();
      }, Math.max(100, greetingDuration));
    },
    undefined,
    (error) => {
      console.warn('Winston 3D model could not be loaded; using static avatar.', error);
    }
  );

  const observer = new ResizeObserver(resize);
  observer.observe(visual);
  document.addEventListener('winston:page', (event) => setPageState(event.detail.page));
  document.addEventListener('visibilitychange', () => {
    isVisible = !document.hidden;
  });

  const clock = new THREE.Clock();
  renderer.setAnimationLoop(() => {
    const delta = Math.min(clock.getDelta(), 0.05);
    if (isVisible && mixer) mixer.update(delta);
    renderer.render(scene, camera);
  });
}
