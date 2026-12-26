(() => {
  'use strict';

  // Motion and coordinates stay in the original 512x620 logical space.
  // The canvas and glyph atlas render at 2x for sharper letter edges.
  const W = 512;
  const H = 620;
  const RS = 2;
  const CX = W / 2;
  const CY = 300;
  const CELL_W = 7;
  const CELL_H = 11;
  const TILE_W = CELL_W * RS;
  const TILE_H = CELL_H * RS;
  const BANK_Y = 936;
  const ROSE_BANK = [0, 14, 28];
  const SECTOR_RANK = [3, 1, 0, 2, 4];
  const BLOOM_TIME = 5.05;
  const DISSOLVE_TIME = 8.2;

  const canvas = document.getElementById('flower');
  const ctx = canvas.getContext('2d', { alpha: false });
  ctx.imageSmoothingEnabled = false;
  const glowCanvas = document.createElement('canvas');
  glowCanvas.width = canvas.width;
  glowCanvas.height = canvas.height;
  const glowCtx = glowCanvas.getContext('2d');
  glowCtx.imageSmoothingEnabled = false;
  const status = document.getElementById('hint');
  const intro = document.getElementById('intro');
  const openFlowerButton = document.getElementById('openFlower');
  const tg = window.Telegram?.WebApp;
  if (tg) {
    try { tg.ready(); tg.expand(); } catch (_) { /* normal browser preview */ }
  }

  let glyphs = [];
  let atlas = null;
  let lastPose = [];
  let ordinaryParticles = [];
  let heartParticles = [];
  let state = 'loading';
  let stateStart = performance.now();
  let globalTime = 0;
  let flowerSpinTime = 0;
  let lastFrameTime = performance.now();
  let scatterTime = 0;

  const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
  const ease = (v) => { v = clamp(v); return v * v * (3 - 2 * v); };

  function makePose(bloom, time, spinning = false) {
    const b = ease(bloom);
    const breathing = 1 + (spinning ? 0.018 : 0.004) * Math.sin(time * 1.05);
    const yaw = spinning ? time * 0.46 : 0;
    const cy = Math.cos(yaw), sy = Math.sin(yaw);
    const roll = spinning ? 0.024 * Math.sin(time * 0.55) : 0;
    const cr = Math.cos(roll), sr = Math.sin(roll);
    const out = [];

    for (const g of glyphs) {
      // The inner layers begin first; five petal sectors follow one another.
      const layerDelay = (3 - g.layer) * 0.07;
      const sectorDelay = SECTOR_RANK[g.sector] * 0.055;
      const delay = Math.min(0.52, layerDelay + sectorDelay);
      const opened = ease((b - delay) / Math.max(0.001, 1 - delay));
      const scale = 0.055 + 0.945 * opened;

      const dx = (g.x + CELL_W * 0.5 - CX) * scale * breathing;
      const dy = (g.y + CELL_H * 0.5 - CY) * scale * breathing;

      // A small sector-specific fold makes the petals unfold rather than
      // simply scaling the whole rose at once.
      const foldDirection = (g.sector === 0 || g.sector === 2 || g.sector === 4) ? -1 : 1;
      const fold = (1 - opened) * foldDirection * 0.13;
      const cf = Math.cos(fold), sf = Math.sin(fold);
      let x = dx * cf - dy * sf;
      let y = dx * sf + dy * cf;

      const phase = time * 0.82 + g.sector * (2 * Math.PI / 5) + g.phase * 0.22;
      const radialWave = Math.sin(phase + g.radius * 0.006);
      const tangentWave = Math.cos(phase * 0.83 + g.phase);
      const amp = (1.25 + (3 - g.layer) * 0.18) * opened;
      const tx = -Math.sin(g.theta), ty = Math.cos(g.theta);
      const rx = Math.cos(g.theta), ry = Math.sin(g.theta);
      x += tx * radialWave * amp * 1.7 + rx * tangentWave * amp * 0.75;
      y += ty * radialWave * amp * 1.7 + ry * tangentWave * amp * 0.75;

      // Approximate the rounded depth of a rose and rotate it around its
      // vertical axis. This produces a slow 3D-like turn using the same glyphs.
      const domeRadius = Math.sqrt((x / 248) ** 2 + (y / 235) ** 2);
      const domeDepth = Math.sqrt(Math.max(0, 1 - domeRadius * domeRadius)) * 58;
      const depth = domeDepth + (g.layer - 1.5) * 3 - 28;
      const turnedX = x * cy + depth * sy;
      const turnedZ = -x * sy + depth * cy;
      const perspective = 760 / Math.max(580, 760 - turnedZ);
      const projectedX = turnedX * perspective;
      const projectedY = y * perspective;
      const finalX = projectedX * cr - projectedY * sr;
      const finalY = projectedX * sr + projectedY * cr;

      out.push({
        ...g,
        x: CX + finalX - CELL_W * 0.5,
        y: CY + finalY - CELL_H * 0.5,
        alpha: ease((opened - 0.025) / 0.72),
        depth: turnedZ
      });
    }

    // Draw the far side first so the nearer glyphs sit naturally on top.
    if (spinning) out.sort((a, b) => a.depth - b.depth);
    return out;
  }

  function drawTiles(items) {
    glowCtx.clearRect(0, 0, glowCanvas.width, glowCanvas.height);
    glowCtx.globalCompositeOperation = 'source-over';
    glowCtx.filter = 'brightness(1.16) contrast(1.20)';
    for (const g of items) {
      if (g.alpha <= 0.012) continue;
      const x = Math.round(g.x * RS);
      const y = Math.round(g.y * RS);
      glowCtx.globalAlpha = clamp(g.alpha);
      glowCtx.drawImage(atlas, g.sx, g.sy, TILE_W, TILE_H, x, y, TILE_W, TILE_H);
    }
    glowCtx.globalAlpha = 1;
    glowCtx.filter = 'none';

    ctx.fillStyle = '#000';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.save();
    ctx.globalCompositeOperation = 'screen';
    ctx.globalAlpha = 0.48;
    ctx.filter = 'blur(10px)';
    ctx.drawImage(glowCanvas, 0, 0);
    ctx.filter = 'none';
    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = 'source-over';
    ctx.drawImage(glowCanvas, 0, 0);
    ctx.restore();
  }

  function heartOutlinePoints(count = 104) {
    const dense = [];
    const samples = 2400;
    for (let i = 0; i < samples; i++) {
      const t = 2 * Math.PI * i / samples;
      const x = 16 * Math.pow(Math.sin(t), 3);
      const y = 13 * Math.cos(t) - 5 * Math.cos(2*t) - 2 * Math.cos(3*t) - Math.cos(4*t);
      dense.push([x, -y]);
    }
    const lengths = [0];
    for (let i = 1; i < dense.length; i++) {
      lengths.push(lengths[i - 1] + Math.hypot(dense[i][0] - dense[i - 1][0], dense[i][1] - dense[i - 1][1]));
    }
    const closing = Math.hypot(dense[0][0] - dense[dense.length - 1][0], dense[0][1] - dense[dense.length - 1][1]);
    const total = lengths[lengths.length - 1] + closing;
    const points = [];
    for (let k = 0; k < count; k++) {
      const target = total * k / count;
      let j = 0;
      while (j + 1 < lengths.length && lengths[j + 1] < target) j++;
      const next = Math.min(j + 1, dense.length - 1);
      const span = (next === j) ? closing : lengths[next] - lengths[j];
      const f = (target - lengths[j]) / Math.max(1e-8, span);
      const px = dense[j][0] + (dense[next][0] - dense[j][0]) * f;
      const py = dense[j][1] + (dense[next][1] - dense[j][1]) * f;
      points.push([CX + px * 6, CY + 7 + py * 5.7]);
    }
    return points;
  }

  function makeTransition(source) {
    let seed = 0x7A21C9D3;
    const random = () => {
      seed = (seed * 1664525 + 1013904223) >>> 0;
      return seed / 4294967296;
    };
    const flowerSource = source.filter(g => g.layer < 4);
    const targets = heartOutlinePoints(104);
    const chosen = new Set(targets.map((_, i) => Math.round(i * (flowerSource.length - 1) / (targets.length - 1))));
    const ordinarySource = flowerSource.filter((_, i) => !chosen.has(i));
    const ordinary = ordinarySource.map(g => {
      const jitter = random() * 2 - 1;
      const speed = 24 + random() * 18;
      return {
        ...g,
        vx: Math.cos(g.theta) * speed - Math.sin(g.theta) * jitter * 12,
        vy: Math.sin(g.theta) * speed + Math.cos(g.theta) * jitter * 10,
        delay: random() * 0.55
      };
    });
    const selected = [...chosen].sort((a, b) => a - b).map(i => flowerSource[i]);
    const heart = selected.map((g, i) => ({
      ...g,
      sx: ROSE_BANK[i % 3], sy: BANK_Y,
      alpha: 0, delay: random() * 0.48,
      phase: random() * Math.PI * 2,
      tx: targets[i][0] - CELL_W / 2,
      ty: targets[i][1] - CELL_H / 2
    }));
    return { ordinary, heart };
  }

  function drawHeartTitle(alpha = 1) {
    if (alpha <= 0.001) return;
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.font = 'bold 58px monospace';
    ctx.lineJoin = 'round';
    ctx.shadowColor = 'rgba(242, 129, 188, 0.38)';
    ctx.shadowBlur = 16;
    ctx.lineWidth = 5;
    ctx.strokeStyle = '#E66EAA';
    ctx.strokeText('С+М', CX * RS, (CY + 7) * RS);
    ctx.shadowBlur = 0;
    ctx.fillStyle = '#FFF0C3';
    ctx.fillText('С+М', CX * RS, (CY + 7) * RS);
    ctx.restore();
  }

  function drawHeartFinal() {
    const final = heartParticles.map(h => ({ ...h, x: h.tx, y: h.ty, alpha: 1 }));
    drawTiles(final);
    drawHeartTitle(1);
  }

  function drawTransition(elapsed) {
    const moved = [];
    for (const p of ordinaryParticles) {
      const local = elapsed - p.delay;
      if (local <= 0) {
        moved.push(p);
        continue;
      }
      const angle0 = Math.atan2(p.vy, p.vx);
      const spin = local * 2.25 + p.phase;
      const radius = 18 + 35 * local + 3.2 * local * local;
      const x = p.x + Math.cos(angle0 + spin) * radius;
      let y = p.y + Math.sin(angle0 + spin) * radius * 0.78;
      y -= 4 * Math.sin(spin * 0.65);
      const alpha = 1 - ease((elapsed - 2.7) / 2.7);
      if (alpha > 0.012) moved.push({ ...p, x, y, alpha });
    }

    for (const h of heartParticles) {
      const progress = ease((elapsed - h.delay) / 5.4);
      const swirl = (1 - progress) * 34;
      const angle = h.phase + elapsed * 3.1;
      const x = h.x + (h.tx - h.x) * progress + Math.cos(angle) * swirl;
      const y = h.y + (h.ty - h.y) * progress + Math.sin(angle) * swirl * 0.72;
      const alpha = ease((elapsed - 0.35) / 1.35);
      moved.push({ ...h, x, y, alpha });
    }

    drawTiles(moved);
    if (elapsed >= 4.6) drawHeartTitle(ease((elapsed - 4.6) / 1.2));
  }

  function setHint(text) {
    if (status) status.textContent = text;
  }

  function startBloom() {
    state = 'blooming';
    stateStart = performance.now();
    flowerSpinTime = 0;
    scatterTime = 0;
    ordinaryParticles = [];
    heartParticles = [];
    setHint('цветок собирается');
  }

  function startScatter() {
    if (state === 'scattering') return;
    const result = makeTransition(lastPose.length ? lastPose : makePose(1, globalTime));
    ordinaryParticles = result.ordinary;
    heartParticles = result.heart;
    scatterTime = 0;
    state = 'scattering';
    setHint('буквы кружатся и собираются в сердце');
  }

  function toggle() {
    if (state === 'flower' || state === 'blooming') startScatter();
    else startBloom();
  }

  function frame(now) {
    const dt = Math.min(0.05, Math.max(0, (now - lastFrameTime) / 1000));
    lastFrameTime = now;
    globalTime += dt;

    if (state === 'blooming') {
      const age = (now - stateStart) / 1000;
      const bloom = ease((age - 0.18) / BLOOM_TIME);
      lastPose = makePose(bloom, age, false);
      drawTiles(lastPose);
      if (age >= 5.25) {
        state = 'flower';
        flowerSpinTime = 0;
        setHint('коснись цветка');
      }
    } else if (state === 'flower') {
      flowerSpinTime += dt;
      lastPose = makePose(1, flowerSpinTime, true);
      drawTiles(lastPose);
    } else if (state === 'scattering') {
      scatterTime += dt;
      drawTransition(scatterTime);
      if (scatterTime >= DISSOLVE_TIME) {
        state = 'heart';
        setHint('коснись, чтобы цветок расцвёл снова');
        drawHeartFinal();
      }
    } else if (state === 'heart') {
      drawHeartFinal();
    }
    requestAnimationFrame(frame);
  }

  canvas.addEventListener('pointerdown', (event) => {
    event.preventDefault();
    if (state !== 'loading') toggle();
  }, { passive: false });
  openFlowerButton?.addEventListener('click', () => {
    if (state !== 'intro') return;
    intro?.classList.add('hidden');
    startBloom();
    requestAnimationFrame(frame);
  });

  window.addEventListener('keydown', (event) => {
    if (state === 'loading' || state === 'intro' || state === 'error') return;
    if (event.code === 'Space') { event.preventDefault(); toggle(); }
    if (event.key.toLowerCase() === 'r') startBloom();
  });

  const glyphMap = window.FLOWER_GLYPH_MAP;
  if (!glyphMap || !Array.isArray(glyphMap.glyphs) || glyphMap.glyphs.length < 100) {
    state = 'error';
    setHint('не найден flower_glyph_map.js — проверь, что файлы проекта лежат вместе');
    if (status) status.style.color = '#ff8797';
    console.error('Flower load failed: missing or invalid FLOWER_GLYPH_MAP');
  } else {
    new Promise((resolve, reject) => {
      const image = new Image();
      image.onload = () => resolve(image);
      image.onerror = () => reject(new Error('Не загрузился flower_glyph_atlas.png. Проверь, что он лежит рядом с index.html.'));
      image.src = './flower_glyph_atlas.png';
    }).then(image => {
      glyphs = glyphMap.glyphs;
      atlas = image;
      state = 'intro';
      setHint('нажми «Открыть»');
      ctx.fillStyle = '#000';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
    }).catch(error => {
      state = 'error';
      setHint(error.message);
      if (status) status.style.color = '#ff8797';
      ctx.fillStyle = '#000';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      console.error('Flower load failed:', error);
    });
  }
})();
