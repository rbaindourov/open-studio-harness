(function () {
  'use strict';

  const state = {
    user: null,
    nodes: [],
    catalog: { models: [], cinema_presets: {}, loras: [] },
    characters: [],
    economy: null,
    jobs: [],
    selectedModelId: '',
    studioFilter: 'all',
  };

  const $ = (id) => document.getElementById(id);

  function esc(str) {
    return String(str == null ? '' : str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function switchTab(tabName) {
    document.querySelectorAll('.osh-nav-btn').forEach((btn) => {
      btn.classList.toggle('is-active', btn.dataset.tab === tabName);
    });
    ['studio', 'nodes', 'economy', 'characters'].forEach((t) => {
      const el = $('tab-' + t);
      if (el) el.hidden = t !== tabName;
    });
  }

  function populateSelect(el, items, valueKey, labelKey) {
    if (!el || !Array.isArray(items)) return;
    el.innerHTML = items
      .map((it) => `<option value="${esc(it[valueKey])}">${esc(it[labelKey])}</option>`)
      .join('');
  }

  function renderHeader() {
    if (state.user) {
      $('hdr-username').textContent = state.user.username;
      $('hdr-credits').textContent = Number(state.user.credits_balance || 0).toFixed(2);
    }
    const onlineCount = state.nodes.filter((n) => n.online).length;
    $('nav-node-count').textContent = `${onlineCount}/${state.nodes.length}`;

    if (state.economy && state.economy.token) {
      const t = state.economy.token;
      $('ribbon-symbol').textContent = t.symbol;
      $('ribbon-contrib-pct').textContent = `${t.contributor_share_pct}%`;
      $('ribbon-op-pct').textContent = `${t.operator_fee_pct}%`;
      $('eco-symbol-h').textContent = t.symbol;
    }
  }

  function renderModels() {
    const grid = $('model-grid');
    const models = (state.catalog.models || []).filter(
      (m) => state.studioFilter === 'all' || m.studio === state.studioFilter
    );
    if (!state.selectedModelId || !models.some((m) => m.id === state.selectedModelId)) {
      const avail = models.find((m) => m.available) || models[0];
      state.selectedModelId = avail ? avail.id : '';
    }
    grid.innerHTML = models
      .map((m) => {
        const selected = m.id === state.selectedModelId ? 'is-selected' : '';
        const offline = m.available ? '' : 'is-offline';
        const tagClass = m.studio === 'cinema' ? 'is-cinema' : m.studio === '3d' ? 'is-3d' : '';
        return `
          <button type="button" class="osh-model-card ${selected} ${offline}" data-model-id="${esc(m.id)}">
            <div class="osh-model-top">
              <span class="osh-tag ${tagClass}">${esc(m.studio)}</span>
              <span class="osh-tag is-gold">${Number(m.quote.total_credits).toFixed(1)} cr</span>
            </div>
            <div class="osh-model-name">${esc(m.name)}</div>
            <p class="osh-model-desc">${esc(m.best_for)}</p>
            <div class="osh-model-meta">
              <span>${m.available ? `${m.eligible_hosts.length} node(s) ready` : 'No matching GPU'}</span>
              <span>${esc(m.typical_seconds)}</span>
            </div>
          </button>`;
      })
      .join('');

    grid.querySelectorAll('.osh-model-card').forEach((card) => {
      card.addEventListener('click', () => {
        state.selectedModelId = card.dataset.modelId || '';
        renderModels();
        updateQuoteBar();
      });
    });
    updateQuoteBar();
  }

  function updateQuoteBar() {
    const model = (state.catalog.models || []).find((m) => m.id === state.selectedModelId);
    if (!model) return;
    const w = Number($('sel-width').value || 1024);
    const h = Number($('sel-height').value || 576);
    const mp = Math.max(0.25, (w * h) / 1000000);
    const credits = model.pricing.base_credits + mp * (model.pricing.per_megapixel_credits || 0);
    const sym = state.economy?.token?.symbol || 'MCH';
    const bps = state.economy?.token?.operator_fee_bps ?? 1500;
    const rate = state.economy?.token?.credits_per_token || 1.0;
    const tokens = credits / rate;
    const opMch = (tokens * bps) / 10000;
    const contribMch = Math.max(0, tokens - opMch);

    $('quote-credits').textContent = credits.toFixed(2);
    $('quote-contrib').textContent = `${contribMch.toFixed(3)} ${sym}`;
    $('quote-op').textContent = `${opMch.toFixed(3)} ${sym}`;

    const selNode = $('sel-node');
    const prev = selNode.value;
    const opts = ['<option value="auto">Auto (Best Online Node)</option>'].concat(
      (model.eligible_hosts || []).map((nid) => `<option value="${esc(nid)}">${esc(nid)}</option>`)
    );
    selNode.innerHTML = opts.join('');
    if (prev && (model.eligible_hosts || []).includes(prev)) selNode.value = prev;
  }

  function renderNodes() {
    const grid = $('node-grid');
    const sym = state.economy?.token?.symbol || 'MCH';
    grid.innerHTML = state.nodes
      .map((n) => {
        const gpu = n.gpu || {};
        const pct = gpu.vram_total_mb ? Math.round((gpu.vram_used_mb / gpu.vram_total_mb) * 100) : 0;
        const tBadge = n.transport === 'pull' ? 'PULL (NAT)' : n.transport === 'push' ? 'PUSH (LAN)' : 'LOCAL HUB';
        return `
          <article class="osh-node-card">
            <div class="osh-model-top">
              <span class="osh-tag">${esc(tBadge)}</span>
              <span class="osh-status ${n.online ? 'completed' : 'failed'}">${n.online ? 'ONLINE' : 'OFFLINE'}</span>
            </div>
            <h3>${esc(n.display_name || n.node_id)}</h3>
            <p class="osh-muted">${esc(gpu.name || 'CPU Only')} ${gpu.vram_total_mb ? `(${gpu.vram_free_mb}/${gpu.vram_total_mb} MB free)` : ''}</p>
            <div class="osh-vram-bar"><div class="osh-vram-fill" style="width:${pct}%"></div></div>
            <div class="osh-model-meta">
              <span>Reputation: <strong>${Number(n.reputation_score || 100).toFixed(1)}</strong></span>
              <span>Jobs: <strong>${n.completed_jobs || 0}</strong> ok / ${n.failed_jobs || 0} err</span>
            </div>
            <div class="osh-model-meta" style="margin-top:6px;">
              <span>Pending: <strong class="is-mch">${Number(n.pending_mch || 0).toFixed(3)} ${esc(sym)}</strong></span>
              <span>Settled: <strong>${Number(n.settled_mch || 0).toFixed(3)} ${esc(sym)}</strong></span>
            </div>
            <p class="osh-muted" style="margin:6px 0 0;word-break:break-all;">Wallet: ${esc(n.wallet_address || 'Not bound')}</p>
          </article>`;
      })
      .join('');
  }

  function renderJobs() {
    const list = $('job-list');
    const sym = state.economy?.token?.symbol || 'MCH';
    $('feed-count').textContent = `${state.jobs.length} jobs`;
    if (!state.jobs.length) {
      list.innerHTML = '<p class="osh-muted">No renders yet. Choose a model on the left and click Generate on GPU Mesh.</p>';
      return;
    }
    list.innerHTML = state.jobs
      .map((j) => {
        const imgs = (j.artifacts || [])
          .filter((a) => a.kind === 'image' && a.url)
          .map((a) => `<a href="${esc(a.url)}" target="_blank" rel="noopener"><img class="osh-job-img" src="${esc(a.url)}" alt="${esc(a.label || j.model_name)}" /></a>`)
          .join('');
        const settleText =
          j.escrow_status === 'settled'
            ? `Settled: <strong class="is-mch">+${Number(j.contributor_reward_mch).toFixed(3)} ${esc(sym)}</strong> → ${esc(j.assigned_node)} | +${Number(j.operator_fee_mch).toFixed(3)} ${esc(sym)} operator`
            : j.escrow_status === 'refunded'
            ? `Refunded ${Number(j.quoted_credits).toFixed(2)} credits to creator`
            : `Escrow held: ${Number(j.quoted_credits).toFixed(2)} credits`;
        return `
          <article class="osh-job-card">
            <div class="osh-job-head">
              <div>
                <strong>${esc(j.model_name)}</strong>
                <span class="osh-muted">· ${esc(j.assigned_node || j.requested_node)}</span>
                ${j.pipeline_id ? `<span class="osh-tag">Pipeline #${j.pipeline_step + 1}</span>` : ''}
                ${j.compare_group_id ? `<span class="osh-tag is-cinema">A/B Compare</span>` : ''}
              </div>
              <span class="osh-status ${esc(j.status)}">${esc(j.status)} ${Math.round((j.progress || 0) * 100)}%</span>
            </div>
            <p class="osh-muted" style="margin:0 0 6px;">${esc(j.compiled_prompt || j.prompt || '(image/3d task)')}</p>
            ${imgs}
            ${j.error ? `<p style="color:#f87171;font-size:0.8rem;margin:4px 0;">${esc(j.error)}</p>` : ''}
            <div class="osh-settle-strip">
              <span>${settleText}</span>
            </div>
          </article>`;
      })
      .join('');
  }

  function renderEconomy() {
    if (!state.economy) return;
    const t = state.economy.token;
    const tot = state.economy.totals;
    $('kpi-op-mch').textContent = `${Number(tot.operator_treasury_mch).toFixed(3)} ${t.symbol}`;
    $('kpi-contrib-mch').textContent = `${Number(tot.total_contributor_earned_mch).toFixed(3)} ${t.symbol}`;
    $('kpi-pending-mch').textContent = `${Number(tot.pending_contributor_mch).toFixed(3)} ${t.symbol}`;
    $('kpi-escrow').textContent = `${Number(tot.active_escrow_credits).toFixed(2)} Credits`;

    $('ledger-tbody').innerHTML = (state.economy.recent_ledger || [])
      .map(
        (e) => `
          <tr>
            <td><span class="osh-tag">${esc(e.entry_type)}</span></td>
            <td>${esc(e.account_id)}</td>
            <td>${Number(e.delta_credits).toFixed(2)}</td>
            <td class="is-mch">${Number(e.delta_mch).toFixed(4)} ${esc(e.token_symbol)}</td>
            <td>${esc(e.job_id || e.batch_id || e.external_ref || '—')}</td>
            <td>${esc(e.memo)}</td>
          </tr>`
      )
      .join('');
  }

  function renderCharactersAndLoras() {
    const sel = $('sel-character');
    const prev = sel.value;
    sel.innerHTML =
      '<option value="">None (Freeform)</option>' +
      state.characters
        .map((c) => `<option value="${esc(c.char_id)}">${esc(c.name)} (${esc(c.trigger_token)})</option>`)
        .join('');
    if (prev) sel.value = prev;

    $('char-grid').innerHTML = state.characters.length
      ? state.characters
          .map(
            (c) => `
            <div class="osh-node-card">
              <h3>${esc(c.name)}</h3>
              <p class="osh-muted">Trigger: <code>${esc(c.trigger_token)}</code></p>
              <p class="osh-muted">${esc(c.style_notes || 'No extra notes')}</p>
            </div>`
          )
          .join('')
      : '<p class="osh-muted">No Character IDs saved yet. Create one above to maintain visual identity across shots.</p>';

    const loras = state.catalog.loras || [];
    $('lora-grid').innerHTML = loras.length
      ? loras
          .map(
            (l) => `
            <div class="osh-node-card">
              <h3>${esc(l.name || l.filename)}</h3>
              <p class="osh-muted">${esc(l.filename)} (${l.size_mb || 0} MB)</p>
              <p class="osh-muted">Trigger: <code>${esc(l.trigger_token || 'none')}</code></p>
            </div>`
          )
          .join('')
      : '<p class="osh-muted">No custom .safetensors LoRAs uploaded yet.</p>';
  }

  function buildFormParams() {
    return {
      prompt: $('inp-prompt').value.trim() || 'Cyberpunk rain-lit architectural boulevard at midnight',
      camera_body: $('sel-camera-body').value,
      lens: $('sel-lens').value,
      aperture: $('sel-aperture').value,
      camera_motion: $('sel-motion').value,
      lighting_vibe: $('sel-lighting').value,
      character_id: $('sel-character').value,
      width: Number($('sel-width').value || 1024),
      height: Number($('sel-height').value || 576),
      seed: Number($('inp-seed').value || 42),
    };
  }

  async function refreshUser() {
    const r = await fetch('/v1/users/me');
    if (r.ok) {
      const d = await r.json();
      state.user = d.user;
      renderHeader();
    }
  }

  async function bootstrap() {
    const r = await fetch('/v1/studio/bootstrap');
    const data = await r.json();
    state.user = data.user;
    state.nodes = data.nodes || [];
    state.catalog = data.catalog || state.catalog;
    state.characters = data.characters || [];
    state.economy = data.economy || null;
    state.jobs = data.jobs || [];

    const presets = data.cinema_presets || {};
    populateSelect($('sel-camera-body'), presets.camera_bodies, 'id', 'label');
    populateSelect($('sel-lens'), presets.lenses, 'id', 'label');
    populateSelect($('sel-aperture'), presets.apertures, 'id', 'label');
    populateSelect($('sel-motion'), presets.camera_motions, 'id', 'label');
    populateSelect($('sel-lighting'), presets.lighting_vibes, 'id', 'label');

    renderHeader();
    renderModels();
    renderNodes();
    renderJobs();
    renderEconomy();
    renderCharactersAndLoras();
  }

  function connectSSE() {
    const es = new EventSource('/v1/events');
    es.onopen = () => {
      $('sse-status').textContent = 'Connected';
    };
    es.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === 'snapshot') {
          state.nodes = msg.hosts || state.nodes;
          state.catalog = msg.catalog || state.catalog;
          state.jobs = msg.jobs || state.jobs;
          state.economy = msg.economy || state.economy;
          renderHeader();
          renderModels();
          renderNodes();
          renderJobs();
          renderEconomy();
        } else if (msg.type === 'host_telemetry') {
          state.nodes = msg.hosts || state.nodes;
          renderHeader();
          renderNodes();
        } else if (msg.type === 'catalog_updated') {
          state.catalog = msg.catalog || state.catalog;
          renderModels();
          renderCharactersAndLoras();
        } else if (msg.type === 'job_update' && msg.job) {
          const idx = state.jobs.findIndex((j) => j.job_id === msg.job.job_id);
          if (idx >= 0) state.jobs[idx] = msg.job;
          else state.jobs.unshift(msg.job);
          renderJobs();
          refreshUser();
        } else if (msg.type === 'economy_update' && msg.economy) {
          state.economy = msg.economy;
          renderEconomy();
          renderHeader();
          refreshUser();
        }
      } catch (_) {}
    };
    es.onerror = () => {
      $('sse-status').textContent = 'Reconnecting...';
    };
  }

  // Event bindings
  document.querySelectorAll('.osh-nav-btn').forEach((btn) => {
    btn.addEventListener('click', () => switchTab(btn.dataset.tab));
  });
  document.querySelectorAll('[data-studio-filter]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.studioFilter = btn.dataset.studioFilter || 'all';
      document.querySelectorAll('[data-studio-filter]').forEach((b) => b.classList.toggle('is-active', b === btn));
      renderModels();
    });
  });
  $('sel-width').addEventListener('change', updateQuoteBar);
  $('sel-height').addEventListener('change', updateQuoteBar);

  $('studio-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const fb = $('studio-feedback');
    if (!state.selectedModelId) {
      fb.textContent = 'Select a model first.';
      return;
    }
    const fd = new FormData();
    fd.append('model_id', state.selectedModelId);
    fd.append('host_id', $('sel-node').value || 'auto');
    fd.append('params_json', JSON.stringify(buildFormParams()));
    const imgFile = $('inp-image-file').files[0];
    const meshFile = $('inp-mesh-file').files[0];
    if (imgFile) fd.append('image', imgFile);
    if (meshFile) fd.append('mesh', meshFile);

    fb.textContent = 'Escrowing credits and dispatching to GPU mesh...';
    const r = await fetch('/v1/jobs', { method: 'POST', body: fd });
    const d = await r.json();
    if (!r.ok) {
      fb.textContent = `Error: ${d.detail || r.statusText}`;
      return;
    }
    state.user = d.user || state.user;
    renderHeader();
    fb.textContent = `Queued ${d.job.job_id} (${d.job.quoted_credits} cr escrowed -> ${d.job.contributor_reward_mch} MCH reward).`;
  });

  $('btn-compare').addEventListener('click', async () => {
    const fb = $('studio-feedback');
    const fd = new FormData();
    fd.append('model_ids_json', JSON.stringify(['echo_txt2img', 'echo_cinema_frame']));
    fd.append('host_id', 'auto');
    fd.append('params_json', JSON.stringify(buildFormParams()));
    const r = await fetch('/v1/compare', { method: 'POST', body: fd });
    const d = await r.json();
    fb.textContent = r.ok ? `Dispatched A/B compare batch ${d.compare_group_id}` : `Error: ${d.detail}`;
  });

  $('btn-pipeline').addEventListener('click', async () => {
    const fb = $('studio-feedback');
    const p = buildFormParams();
    const r = await fetch('/v1/pipelines', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name: 'Cinema Gen -> Cutout -> 2x Upscale',
        steps: [
          { task_id: 'echo_cinema_frame', node_id: 'auto', params: p },
          { task_id: 'rembg_remove_bg', node_id: 'auto', params: {} },
          { task_id: 'realesrgan_upscale', node_id: 'auto', params: { scale: 2 } },
        ],
      }),
    });
    const d = await r.json();
    fb.textContent = r.ok ? `Started 3-step cross-node pipeline ${d.pipeline_id}` : `Error: ${d.detail}`;
  });

  async function depositDemo() {
    const r = await fetch('/v1/users/me/deposit', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ amount_credits: 100, payment_method: 'fiat_card', external_tx_ref: 'demo_ui_topup' }),
    });
    if (r.ok) {
      const d = await r.json();
      state.user = d.user;
      renderHeader();
    }
  }
  $('btn-quick-topup').addEventListener('click', depositDemo);
  $('btn-deposit-100').addEventListener('click', depositDemo);

  $('btn-create-join-code').addEventListener('click', async () => {
    const tok = $('inp-op-token-join').value.trim();
    const label = $('inp-join-label').value.trim();
    const out = $('join-code-output');
    const r = await fetch('/v1/nodes/join-codes', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${tok}` },
      body: JSON.stringify({ label }),
    });
    const d = await r.json();
    out.hidden = false;
    out.textContent = r.ok
      ? `Join Code: ${d.join_code}\n\n# NAT-Friendly Pull Node (Remote Contributor):\n${d.join_command}\n\n# LAN Push Node:\n${d.push_command}`
      : `Error (${r.status}): ${d.detail}`;
  });

  $('btn-prepare-payout').addEventListener('click', async () => {
    const tok = $('inp-op-token-payout').value.trim();
    const minTok = Number($('inp-min-payout').value || 1.0);
    const out = $('payout-batch-output');
    const r = await fetch('/v1/economy/payouts/prepare', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${tok}` },
      body: JSON.stringify({ min_tokens: minTok }),
    });
    const d = await r.json();
    out.hidden = false;
    out.textContent = JSON.stringify(d, null, 2);
  });

  $('char-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const r = await fetch('/v1/characters', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name: $('inp-char-name').value.trim(),
        trigger_token: $('inp-char-trigger').value.trim(),
        style_notes: $('inp-char-notes').value.trim(),
      }),
    });
    if (r.ok) {
      const d = await r.json();
      state.characters.unshift(d.character);
      renderCharactersAndLoras();
      e.target.reset();
    }
  });

  $('lora-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const fb = $('lora-feedback');
    const file = $('inp-lora-file').files[0];
    if (!file) return;
    const fd = new FormData();
    fd.append('file', file);
    fd.append('display_name', $('inp-lora-name').value.trim());
    fd.append('trigger_token', $('inp-lora-trigger').value.trim());
    const r = await fetch('/v1/loras/upload', { method: 'POST', body: fd });
    const d = await r.json();
    fb.textContent = r.ok
      ? `Verified & uploaded ${d.filename} (${d.audit.tensor_count} tensors, sha256 ${d.audit.sha256.slice(0, 12)}...).`
      : `Blocked: ${d.detail}`;
    if (r.ok && d.catalog) {
      state.catalog = d.catalog;
      renderCharactersAndLoras();
    }
  });

  bootstrap().then(connectSSE);
})();
