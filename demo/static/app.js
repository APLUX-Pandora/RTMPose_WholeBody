'use strict';
const $ = id => document.getElementById(id);

const BODY_EDGES = [
  [15,13],[13,11],[16,14],[14,12],[11,12],
  [5,11],[6,12],[5,6],[5,7],[6,8],
  [7,9],[8,10],[1,2],[0,1],[0,2],
  [1,3],[2,4],[3,5],[4,6]
];
const FOOT_EDGES = [[15,17],[15,18],[15,19],[16,20],[16,21],[16,22]];
const HAND_EDGES = [
  [0,1],[1,2],[2,3],[3,4],
  [0,5],[5,6],[6,7],[7,8],
  [0,9],[9,10],[10,11],[11,12],
  [0,13],[13,14],[14,15],[15,16],
  [0,17],[17,18],[18,19],[19,20]
];

const COL_BOX   = '#2ecc71';
const COL_BODY  = '#20e3b2';
const COL_FEET  = '#ff9f1c';
const COL_FACE  = '#72efdd';
const COL_LHAND = '#f72585';
const COL_RHAND = '#ffd166';

let info = null, items = [], running = false, current = null;
let lastResult = null;   // {item, result} for instant redraw on kpt/box toggle

const pause = ms => new Promise(r => setTimeout(r, ms));
function setStatus(text, error = false) { $('status').textContent = text; $('status').classList.toggle('error', error); }

function poseLabel(name) {
  const map = {
    rtmpose_t_wb270e: 'RTMPose-t (256×192)',
    rtmpose_s_wb270e: 'RTMPose-s (256×192)',
    rtmpose_m_wb270e: 'RTMPose-m (256×192)',
    rtmpose_l_wb270e: 'RTMPose-l (256×192)',
    rtmpose_l_wb270e_384x288: 'RTMPose-l (384×288)',
  };
  return map[name] || name;
}
function detLabel(name) {
  const map = {
    rtmdet_nano_person: 'RTMDet-nano (320)',
    rtmdet_m_person: 'RTMDet-m (640)',
  };
  return map[name] || name;
}

function refresh() {
  $('estimate').disabled = running || !info || items.length !== 1;
  $('clear').disabled = running || items.length === 0;
  $('model').disabled = $('detector').disabled = $('precision').disabled = running || !current;
  $('input-placeholder').hidden = items.length > 0;
  $('input-title').textContent = items.length ? items[0].name : 'Choose an image';
  document.querySelectorAll('.sample').forEach(btn => {
    btn.classList.toggle('active', items.some(it => it.sample === btn.dataset.name));
  });
  $('inputs').replaceChildren(...items.map(item => {
    const div = document.createElement('div'); div.className = 'thumb';
    const img = new Image(); img.src = item.url; img.alt = item.name;
    div.append(img);
    return div;
  }));
}

function clearResults() {
  lastResult = null;
  $('results').replaceChildren();
  $('result-placeholder').hidden = false;
  $('m-persons').textContent = '—';
  $('m-time').textContent = '—';
  $('summary').textContent = 'Ready when you are';
}

function add(item) {
  items = [item];
  clearResults();
  refresh();
  setStatus(`Selected ${item.name}. Click Estimate to run.`);
}

function drawSkeletons(canvas, img, res) {
  canvas.width = res.width;
  canvas.height = res.height;
  const ctx = canvas.getContext('2d');
  ctx.drawImage(img, 0, 0, res.width, res.height);

  const kptThr = Number($('kpt').value);
  const drawBoxes = $('draw-boxes').checked;
  const scale = Math.max(1, Math.min(res.width, res.height) / 540);
  const lineW = Math.max(1.5, 2.0 * scale);
  const handW = Math.max(1.0, 1.3 * scale);
  const jointR = Math.max(2.0, 2.8 * scale);

  const drawEdges = (kpts, sc, edges, color, width, offset = 0) => {
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.lineCap = 'round';
    ctx.beginPath();
    for (const [a0, b0] of edges) {
      const a = a0 + offset, b = b0 + offset;
      if (sc[a] >= kptThr && sc[b] >= kptThr) {
        ctx.moveTo(kpts[a][0], kpts[a][1]);
        ctx.lineTo(kpts[b][0], kpts[b][1]);
      }
    }
    ctx.stroke();
  };

  for (const p of res.persons) {
    if (drawBoxes) {
      const [x1, y1, x2, y2] = p.box;
      ctx.strokeStyle = COL_BOX;
      ctx.lineWidth = lineW;
      ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
      const tag = `person ${(p.score * 100).toFixed(0)}%`;
      ctx.font = `600 ${Math.round(12 * scale)}px system-ui, sans-serif`;
      const tw = ctx.measureText(tag).width + 10 * scale;
      const th = 18 * scale;
      const ty = Math.max(0, y1 - th);
      ctx.fillStyle = COL_BOX;
      ctx.fillRect(x1, ty, tw, th);
      ctx.fillStyle = '#0b1b12';
      ctx.fillText(tag, x1 + 5 * scale, ty + 13 * scale);
    }

    const kpts = p.keypoints, sc = p.scores;
    if (!kpts || !sc) continue;

    if (kpts.length >= 17) {
      drawEdges(kpts, sc, BODY_EDGES, COL_BODY, lineW);
      for (let i = 0; i < 17; ++i) {
        if (sc[i] >= kptThr) {
          ctx.fillStyle = COL_BODY;
          ctx.beginPath(); ctx.arc(kpts[i][0], kpts[i][1], jointR, 0, Math.PI * 2); ctx.fill();
          ctx.fillStyle = '#ffffff';
          ctx.beginPath(); ctx.arc(kpts[i][0], kpts[i][1], jointR * 0.45, 0, Math.PI * 2); ctx.fill();
        }
      }
    }
    if (kpts.length >= 23) {
      drawEdges(kpts, sc, FOOT_EDGES, COL_FEET, handW);
      ctx.fillStyle = COL_FEET;
      for (let i = 17; i < 23; ++i) {
        if (sc[i] >= kptThr) {
          ctx.beginPath(); ctx.arc(kpts[i][0], kpts[i][1], jointR * 0.75, 0, Math.PI * 2); ctx.fill();
        }
      }
    }
    if (kpts.length >= 91) {
      ctx.fillStyle = COL_FACE;
      for (let i = 23; i < 91; ++i) {
        if (sc[i] >= kptThr) {
          ctx.beginPath(); ctx.arc(kpts[i][0], kpts[i][1], Math.max(1.2, jointR * 0.5), 0, Math.PI * 2); ctx.fill();
        }
      }
    }
    if (kpts.length >= 133) {
      drawEdges(kpts, sc, HAND_EDGES, COL_LHAND, handW, 91);
      ctx.fillStyle = COL_LHAND;
      for (let i = 91; i < 112; ++i) {
        if (sc[i] >= kptThr) {
          ctx.beginPath(); ctx.arc(kpts[i][0], kpts[i][1], Math.max(1.3, jointR * 0.55), 0, Math.PI * 2); ctx.fill();
        }
      }
      drawEdges(kpts, sc, HAND_EDGES, COL_RHAND, handW, 112);
      ctx.fillStyle = COL_RHAND;
      for (let i = 112; i < 133; ++i) {
        if (sc[i] >= kptThr) {
          ctx.beginPath(); ctx.arc(kpts[i][0], kpts[i][1], Math.max(1.3, jointR * 0.55), 0, Math.PI * 2); ctx.fill();
        }
      }
    }
  }
}

function render(item, res) {
  const wrap = document.createElement('div'); wrap.className = 'result-card';
  const canvas = document.createElement('canvas');
  wrap.append(canvas);
  const img = new Image();
  img.onload = () => {
    lastResult = {canvas, img, res};
    drawSkeletons(canvas, img, res);
  };
  img.src = item.url;
  return wrap;
}

function redrawLast() {
  if (lastResult) drawSkeletons(lastResult.canvas, lastResult.img, lastResult.res);
}

function showLoading(title, note) { $('loading-title').textContent = title; $('loading-note').textContent = note; $('loading').hidden = false; }
function options(select, values, selected, text = v => v) {
  select.replaceChildren(...values.map(v => new Option(text(v), v, v === selected, v === selected)));
}

function showModel(model) {
  current = model;
  const entry = info.models.find(m => m.name === model.name);
  options($('model'), info.models.map(m => m.name), model.name, poseLabel);
  options($('detector'), info.detectors.map(d => d.name), model.detector, detLabel);
  options($('precision'), entry ? entry.precisions : [model.precision], model.precision);
  $('legend').textContent = `${poseLabel(model.name)} + ${detLabel(model.detector)} · ${model.precision} · ${model.num_keypoints} kpts`;
}

async function switchModel(name, detector, precision) {
  running = true; refresh(); document.body.classList.add('busy');
  const what = `${poseLabel(name)} + ${detLabel(detector)} · ${precision}`;
  showLoading(`Initializing`, `Loading ${what} onto the NPU…`); setStatus(`Loading ${what}…`);
  clearResults();
  try {
    const [response] = await Promise.all([
      fetch('/api/model', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({name, detector, precision})}),
      pause(500),
    ]);
    const data = await response.json();
    if (data.current) showModel(data.current); else showModel(current);
    if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
    setStatus(`${what} is ready (loaded in ${Math.round(data.elapsed_ms)} ms).`);
  } catch (error) { showModel(current); setStatus(error.message, true); }
  finally { running = false; $('loading').hidden = true; document.body.classList.remove('busy'); refresh(); }
}

async function estimate() {
  running = true; refresh(); $('progress').hidden = false; document.body.classList.add('busy');
  setStatus('Estimating whole-body poses…');
  const form = new FormData();
  form.append('score_threshold', $('score').value);
  form.append('max_detections', $('max-det').value);
  for (const item of items) item.sample ? form.append('sample', item.sample) : form.append('image', item.file);
  try {
    const response = await fetch('/api/estimate', {method: 'POST', body: form});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
    $('results').className = 'results';
    $('results').replaceChildren(...data.results.map((r, i) => render(items[i], r)));
    $('result-placeholder').hidden = true;
    const persons = data.results.reduce((n, r) => n + r.persons.length, 0);
    $('m-persons').textContent = persons;
    $('m-time').textContent = `${data.elapsed_ms.toFixed(1)} ms`;
    $('summary').textContent = `${persons} person${persons === 1 ? '' : 's'} · NPU ${data.npu_ms.toFixed(1)} ms (det ${data.detection_ms.toFixed(1)} + pose ${data.pose_ms.toFixed(1)})`;
    showModel(data.current);
    setStatus('Done.');
  } catch (error) { setStatus(error.message, true); }
  finally { running = false; $('progress').hidden = true; document.body.classList.remove('busy'); refresh(); }
}

async function init() {
  $('single-tab').setAttribute('aria-current', 'page');
  $('score').oninput = () => { $('score-value').textContent = Number($('score').value).toFixed(2); };
  $('kpt').oninput = () => { $('kpt-value').textContent = Number($('kpt').value).toFixed(2); redrawLast(); };
  $('draw-boxes').onchange = redrawLast;
  $('upload').onchange = () => { for (const file of $('upload').files) add({name: file.name, url: URL.createObjectURL(file), file}); $('upload').value = ''; };
  $('clear').onclick = () => { items = []; clearResults(); refresh(); };
  $('estimate').onclick = estimate;
  $('model').onchange = () => {
    const entry = info.models.find(m => m.name === $('model').value);
    switchModel(entry.name, $('detector').value, entry.precisions.includes(current.precision) ? current.precision : entry.default);
  };
  $('detector').onchange = () => switchModel(current.name, $('detector').value, current.precision);
  $('precision').onchange = () => switchModel(current.name, current.detector, $('precision').value);
  try {
    const response = await fetch('/api/info');
    info = await response.json();
    $('samples').replaceChildren(...info.samples.map(name => {
      const chip = document.createElement('button'); chip.className = 'sample'; chip.dataset.name = name; chip.title = name;
      const img = new Image(); img.src = `/samples/${encodeURIComponent(name)}`; img.alt = name; chip.append(img);
      chip.onclick = () => { if (!running) add({name, url: img.src, sample: name}); };
      return chip;
    }));
    showModel(info.current); $('loading').hidden = true;
    $('indicator').classList.add('ready'); $('connection').textContent = 'Ready';
    setStatus('Pick a sample or upload a photo, then click Estimate.');
  } catch { $('loading').hidden = true; $('connection').textContent = 'Offline'; setStatus('Cannot reach the server.', true); }
  refresh();
}
init();
