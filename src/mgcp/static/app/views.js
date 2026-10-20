/* The views.
 *
 * Each one answers a question you would act on. Where a number depends on a
 * threshold, the threshold is adjustable and labelled as a choice, because BGE
 * cosine scores cluster high and "a miss" is a judgement, not a fact.
 */

import { api, card, esc, legend, num, pct, shortDate, status, table, tile, twin, wireSort } from './app.js';
import { barsH, forceGraph, histogram, lineChart, quadrant, stackedBars } from './charts.js';

const S1 = 'var(--series-1)';
const S2 = 'var(--series-2)';
const S3 = 'var(--series-3)';
const S4 = 'var(--series-4)';

function head(title, blurb) {
  return `<div class="view-head"><h1>${esc(title)}</h1><p>${blurb}</p></div>`;
}

/* =========================================================== 1. SIGNAL ==== */

async function signal(main) {
  const [sig, ts] = await Promise.all([api('/api/signal'), api('/api/retrieval/timeseries?bucket=month')]);
  const r = sig.retrieval;
  const c = sig.corpus;
  const q = sig.concentration;

  const bridgedPct = pct(r.bridged_share, 1);
  const deadPct = c.lessons ? pct(c.never_retrieved / c.lessons, 0) : '—';
  const topQ = q.most_repeated[0];

  main.innerHTML = `
    ${head('Signal', `Whether the memory is working: what it returns, how well it matches, and what
      it never surfaces. ${num(r.queries)} queries and ${num(r.slots)} returned results, all of it
      measured — nothing here is sampled. ${num(q.distinct_queries)} of those queries are
      different questions.`)}

    ${q.top_query_share > 0.15 && topQ ? `<div class="callout">
      <b>${pct(q.top_query_share, 1)} of every recorded query is the same string:
      <code>${esc(topQ.query)}</code>.</b>
      The hooks issue that one themselves. The git gate mandates
      <code>query_lessons('git commit')</code> before any commit, so it fires once per commit and
      lands here as ${num(topQ.count)} queries. It is a real question, really asked that often, so
      it is not noise and it is not removed. But it is one question, and counting it
      ${num(topQ.count)} times moves every average on this page. So match quality is given twice
      below: once per query, and once per different question counted a single time. Where the two
      disagree, the gap is the share of the evidence the system generated for itself.
    </div>` : ''}

    ${r.bridged_share > 0.15 ? `<div class="callout">
      <b>${bridgedPct} of everything returned arrived without a relevance score.</b>
      Those slots came from the community bridge, which appends neighbours of a matched community.
      Before v2.13 it ranked candidates by <code>usage_count</code> and then incremented that same
      counter, so the few lessons that won early kept winning. Bridged results are scored and
      floored now; this share is the historical record and should fall as new queries land.
    </div>` : ''}

    <div class="grid cols-4">
      ${tile({ label: 'Lessons', value: num(c.lessons),
               sub: `${num(c.never_retrieved)} never surfaced (${deadPct})` })}
      ${tile({ label: 'Median match', value: pct(q.top1_median_per_question, 0),
               sub: `per distinct question — ${pct(r.top1_median, 0)} counting repeats`,
               meter: q.top1_median_per_question })}
      ${tile({ label: 'Unscored share', value: bridgedPct,
               sub: `${num(r.slots_bridged)} of ${num(r.slots)} slots`, meter: r.bridged_share })}
      ${tile({ label: 'Misses', value: num(r.misses),
               sub: `best match below ${pct(r.miss_threshold)} — a chosen line` })}
    </div>

    <div class="grid cols-2" style="margin-top:1rem">
      <section class="card">
        <h2>Match quality over time</h2>
        <p class="note">Mean top-1 score per month, counting only results the search actually
          scored. Volume is a different measure on a different scale, so it gets its own chart
          rather than a second axis.</p>
        <div id="c-quality"></div>
        <div id="t-quality"></div>
      </section>
      <section class="card">
        <h2>Where results came from</h2>
        <p class="note">Matched by relevance versus appended by the community bridge.</p>
        ${legend([{ name: 'matched', color: S1 }, { name: 'bridged (unscored)', color: S2 }])}
        <div id="c-origin"></div>
        <div id="t-origin"></div>
      </section>
    </div>

    <div class="grid cols-2" style="margin-top:1rem">
      ${card('Never surfaced', `${num(c.never_retrieved)} lessons have never been returned by any
        query. Each one is knowledge the system holds and cannot reach.`,
        `<div id="t-dead"></div>`)}
      ${card('Corpus', 'What is stored.', `<div id="t-corpus"></div>`)}
    </div>`;

  lineChart(document.getElementById('c-quality'), ts, {
    x: 'period', y: 'top1_mean', yDomain: [0, 1], yFormat: (v) => `${Math.round(v * 100)}%`,
    label: 'mean top-1',
  });
  document.getElementById('t-quality').innerHTML = twin(table(ts, [
    { key: 'period', label: 'Period' },
    { key: 'scored_queries', label: 'Queries', num: true },
    { key: 'top1_mean', label: 'Mean top-1', num: true, render: (r2) => pct(r2.top1_mean, 1) },
    { key: 'misses', label: 'Misses', num: true },
  ]));

  stackedBars(document.getElementById('c-origin'), ts, {
    x: 'period', keys: ['matched', 'bridged'], colors: [S1, S2],
    names: ['matched', 'bridged'], yLabel: 'slots',
  });
  document.getElementById('t-origin').innerHTML = twin(table(ts, [
    { key: 'period', label: 'Period' },
    { key: 'matched', label: 'Matched', num: true },
    { key: 'bridged', label: 'Bridged', num: true },
    { key: 'queries', label: 'Queries', num: true },
  ]));

  document.getElementById('t-dead').innerHTML = table(
    c.never_retrieved_ids.map((id) => ({ id })),
    [{ key: 'id', label: 'Lesson', render: (x) => `<span class="id">${esc(x.id)}</span>` }],
  );

  document.getElementById('t-corpus').innerHTML = table([
    { k: 'Lessons', v: num(c.lessons) },
    { k: 'Workflows', v: num(c.workflows) },
    { k: 'Queries logged', v: num(r.queries) },
    { k: 'Results returned', v: num(r.slots) },
    { k: 'Queries returning nothing', v: num(r.zero_result_queries) },
  ], [{ key: 'k', label: 'Measure' }, { key: 'v', label: 'Value', num: true }]);
}

/* ======================================================== 2. RETRIEVAL ==== */

async function retrieval(main) {
  main.innerHTML = `
    ${head('Retrieval', `Every query whose best scored result fell below the line. This is the
      retrieval-miss log — the thing that tells you which knowledge exists but cannot be reached
      by the words people actually use.`)}
    <div class="filters">
      <label>Miss threshold
        <input id="thr" type="range" min="0.30" max="0.70" step="0.01" value="0.45">
        <output id="thrOut">45%</output>
      </label>
      <label>Search <input id="q" type="search" placeholder="query text or lesson id"></label>
      <span class="spacer"></span>
      <span class="note" id="count"></span>
    </div>
    <div class="grid cols-2">
      <section class="card">
        <h2>Score distribution</h2>
        <p class="note">Top-1 score for every scored query. The cluster is high because BGE cosine
          similarity is compressed — which is exactly why the miss line is a choice.</p>
        <div id="c-hist"></div>
      </section>
      ${card('Worst matches', 'Lowest-scoring queries first. These are the diagnostic ones.',
        '<div id="t-worst"></div>')}
    </div>
    <div class="grid" style="margin-top:1rem">
      ${card('Miss log', 'Each row is a real query and what came back for it.', '<div id="t-miss"></div>')}
    </div>`;

  const thr = document.getElementById('thr');
  const out = document.getElementById('thrOut');
  const search = document.getElementById('q');

  // one fetch at the widest threshold, then filter client-side so dragging the
  // control does not re-query the server on every tick
  const all = await api('/api/retrieval/misses?threshold=0.70&limit=999');
  const scored = await api('/api/retrieval/timeseries?bucket=month');
  void scored;

  const hist = await api('/api/signal');
  void hist;

  const draw = () => {
    const t = Number(thr.value);
    const needle = search.value.trim().toLowerCase();
    const rows = all.filter((m) => m.top < t)
      .filter((m) => !needle || m.query.toLowerCase().includes(needle)
        || (m.returned || []).some((id) => id.toLowerCase().includes(needle)));
    out.textContent = `${Math.round(t * 100)}%`;
    document.getElementById('count').textContent =
      `${rows.length} of ${all.length} queries below the line`;

    const cols = [
      { key: 'ts', label: 'When', render: (r) => shortDate(r.ts) },
      { key: 'query', label: 'Query', render: (r) => esc(r.query) },
      { key: 'top', label: 'Best', num: true, render: (r) => pct(r.top, 1) },
      { key: 'returned', label: 'Returned', render: (r) =>
        (r.returned || []).map((id) => `<span class="id">${esc(id)}</span>`).join(', ') },
    ];
    wireSort(null, rows, cols, document.getElementById('t-miss'), { sortBy: 'top', desc: false });
    document.getElementById('t-worst').innerHTML = table(rows, cols, { sortBy: 'top', desc: false, max: 10 });
  };

  histogram(document.getElementById('c-hist'), all.map((m) => m.top), { bins: 20 });
  thr.addEventListener('input', draw);
  search.addEventListener('input', draw);
  draw();
}

/* ===================================================== 3. EFFECTIVENESS === */

async function effectiveness(main) {
  const [rows, sig] = await Promise.all([api('/api/effectiveness'), api('/api/signal')]);
  const median = sig.retrieval.top1_median;

  const dead = rows.filter((r) => r.matched === 0 && r.bridged === 0);
  const bridgeHeavy = rows.filter((r) => r.bridged > r.matched && r.bridged > 20);

  main.innerHTML = `
    ${head('Effectiveness', `Every lesson placed by how often relevance matched it and how well it
      scored when it did. Appended (bridged) hits are sized in but never averaged into the score —
      folding them together is what made a good lesson read as 2% relevant.`)}

    <div class="grid cols-4">
      ${tile({ label: 'Lessons', value: num(rows.length) })}
      ${tile({ label: 'Never surfaced', value: num(dead.length),
               sub: 'no match, no append, ever' })}
      ${tile({ label: 'Mostly appended', value: num(bridgeHeavy.length),
               sub: 'bridged more than matched' })}
      ${tile({ label: 'Corpus median', value: pct(median, 0), sub: 'top-1 score' })}
    </div>

    <div class="grid" style="margin-top:1rem">
      <section class="card">
        <h2>Matched vs quality</h2>
        <p class="note">Dot size is total appearances. Click any dot for its record. High-and-right
          earns its place; low-and-right is surfaced often without scoring well. Lessons never
          matched by relevance have no score and so no position — they are counted above and listed
          in the table.</p>
        <div id="c-quad"></div>
        <div id="detail"></div>
      </section>
    </div>

    <div class="grid" style="margin-top:1rem">
      ${card('All lessons', 'Sort any column. This is the chart above, as numbers.', '<div id="t-eff"></div>')}
    </div>`;

  quadrant(document.getElementById('c-quad'), rows, {
    yRef: median,
    onPick: (d) => {
      document.getElementById('detail').innerHTML = `<div class="callout">
        <b>${esc(d.id)}</b><br>${esc(d.trigger)}<br><br>
        matched <b>${d.matched}</b> · appended <b>${d.bridged}</b> ·
        mean when matched <b>${pct(d.mean_matched_score, 1)}</b> ·
        best <b>${pct(d.best_score, 1)}</b><br>
        created ${shortDate(d.created_at)} · last refined ${shortDate(d.last_refined)}
        ${d.tags?.length ? `<br>${d.tags.map((t) => `<span class="pill">${esc(t)}</span>`).join(' ')}` : ''}
      </div>`;
    },
  });

  wireSort(null, rows, [
    { key: 'id', label: 'Lesson', render: (r) => `<span class="id">${esc(r.id)}</span>` },
    { key: 'matched', label: 'Matched', num: true },
    { key: 'bridged', label: 'Appended', num: true },
    { key: 'mean_matched_score', label: 'Mean when matched', num: true,
      render: (r) => pct(r.mean_matched_score, 1) },
    { key: 'best_score', label: 'Best', num: true, render: (r) => pct(r.best_score, 1) },
    { key: 'usage_count', label: 'usage_count', num: true },
    { key: 'last_refined', label: 'Refined', render: (r) => shortDate(r.last_refined) },
  ], document.getElementById('t-eff'), { sortBy: 'matched', desc: true });
}

/* ====================================================== 4. ENFORCEMENT ==== */

async function enforcement(main) {
  const [audit, rules] = await Promise.all([api('/api/gate-audit'), api('/api/enforcement/rules')]);
  const t = audit.totals;
  const captureRate = t.deny ? t.comply / t.deny : 0;
  const contestRate = t.deny ? t.adjudication / t.deny : 0;
  /* An audit-mode rule refuses nothing by construction, and a disabled rule is
   * never reached, so counting either as "never fired" reports a defect that is
   * not there. Only an enabled enforcing rule can fire. */
  const enforcing = rules.filter((r) => !r.error && r.enabled && r.mode !== 'audit');
  const auditRules = rules.filter((r) => !r.error && r.mode === 'audit');
  const neverFired = enforcing.filter((r) => r.fires === 0);
  /* barsH writes its label into innerHTML unescaped, and these labels are rule
   * names read out of gate_audit.jsonl. A telemetry string reached innerHTML
   * raw once before, so escape at the boundary. */
  const safeLabels = (rows) => rows.map((r) => ({ ...r, rule: esc(r.rule) }));

  main.innerHTML = `
    ${head('Enforcement', `What the gates actually did. The audit log records friction, not
      traffic: an allowed call leaves no entry, so every number here is a refusal, a compliance,
      a contest, a human override, a refusal an audit-mode rule would have made, or a correction
      the user typed.`)}

    <div class="callout">
      <b>${num(t.deny)} denials produced ${num(t.comply)} lessons.</b>
      The apology gate exists to force capture at a failure moment; measured against its own
      purpose that is a ${pct(captureRate, 1)} capture rate. Contests outnumber compliances
      ${t.comply ? `${(t.adjudication / t.comply).toFixed(0)}:1` : '—'}.
      ${neverFired.length ? `${neverFired.length} of ${enforcing.length} enabled enforcing rules have never fired once.` : ''}
    </div>

    ${t.would_deny ? `<div class="callout">
      <b>${num(t.would_deny)} refusals exist only as projections.</b>
      ${num(t.audit_rules_projecting)} of ${auditRules.length} audit-mode rules wrote a
      <code>would_deny</code> row. An audit-mode rule allows the tool call. It records the
      refusal it would have made, and it blocked nothing. No denial figure on this page counts
      those rows. Read a sample of ten projections before you promote a rule to enforce.
      ${status('warn', 'audit projection')} marks every audit-mode number below.
    </div>` : ''}

    <div class="grid cols-4">
      ${tile({ label: 'Denials', value: num(t.deny),
               sub: `${num(t.rule_denials)} rule · ${num(t.apology_denials)} apology` })}
      ${tile({ label: 'Would deny', value: num(t.would_deny),
               sub: 'audit mode · nothing refused' })}
      ${tile({ label: 'Lessons written', value: num(t.comply), sub: 'the gate’s purpose', meter: captureRate })}
      ${tile({ label: 'Contested', value: num(t.adjudication), sub: 'on the record', meter: contestRate })}
      ${tile({ label: 'Sessions affected', value: num(t.sessions_affected) })}
      ${tile({ label: 'Armed by the user', value: num(t.arm),
               sub: `${num(t.arm_repeats)} repeat · ${num(t.arm_contested)} contested` })}
    </div>

    <div class="grid" style="margin-top:1rem">
      <section class="card">
        <h2>Activity by day</h2>
        <p class="note">Denials, compliances and contests, plus what audit-mode rules would have
          refused. The audit series is a projection, so it blocked nothing.</p>
        ${legend([{ name: 'deny', color: S1 }, { name: 'comply', color: S3 },
                  { name: 'contest', color: S2 }, { name: 'would deny (audit)', color: S4 }])}
        <div id="c-days"></div>
        <div id="t-days"></div>
      </section>
    </div>

    <div class="grid cols-2" style="margin-top:1rem">
      <section class="card">
        <h2>Which rules fire</h2>
        <p class="note">${status('good', 'enforcing')} Real denials. A rule that never fires is
          either dead or mis-triggered. The log cannot tell you which, so it is counted, not
          judged.</p>
        <div id="c-rules"></div>
      </section>
      <section class="card">
        <h2>Which rules would fire</h2>
        <p class="note">${status('warn', 'audit projection')} Refusals an audit-mode rule would
          have made. Every one of those calls ran. Never add this count to the denials beside
          it. A projection stopped no work.</p>
        <div id="c-would"></div>
      </section>
    </div>

    <div class="grid cols-2" style="margin-top:1rem">
      ${card('Live rules', 'Read from <code>enforcement_rules.json</code>.', '<div id="t-rules"></div>')}
      ${card('Tools denied', 'What the gates actually blocked.', '<div id="t-tools"></div>')}
    </div>

    ${t.arm ? `<div class="callout">
      <b>${num(t.arm)} turns armed the correction gate, and ${num(t.correction_denials)} of them
      refused a call.</b>
      An arming is not a denial. The gate arms from the user's own prompt, so the row is written
      whenever the user corrects the agent, and the agent usually writes the lesson before it
      reaches a gated tool. ${num(t.arm_repeats)} armings matched a stored lesson, which raises
      the exit to a refinement plus a new rule. Read the contest rate on these fires, not the
      precision claimed in <code>docs/scope-correction-armed-gate.md</code>. One agent wrote both
      the corpus and the markers there, so the live rate is the only honest number.
    </div>` : ''}

    ${audit.contest && audit.contest.arm ? `<div class="callout">
      <b>${num(audit.contest.contested)} of ${num(audit.contest.arm)} armings were contested, a
      rate of ${pct(audit.contest.rate || 0, 0)}.</b>
      The bar for dropping this gate is ${pct(audit.contest.bar, 0)} over
      ${audit.contest.min_arms} or more armings, and it was written before any data existed.
      ${audit.contest.decidable
        ? (audit.contest.rate >= audit.contest.bar
            ? `${status('critical', 'at or over the bar')} The pre-registered answer is to drop
               the feature, not to retune the markers.`
            : status('good', 'under the bar'))
        : `${status('warn', 'not yet decidable')} The sample is under ${audit.contest.min_arms}
           armings. This rate is a true figure and not yet a verdict, and tuning a detector on a
           sample this size is how the five attempts in
           <code>docs/apology-gate-what-worked.md</code> failed.`}
      Contests of an apology fire are counted separately, because one adjudication call opens
      both gates and the audit row names which one it answers.
    </div>` : ''}

    <div class="grid cols-2" style="margin-top:1rem">
      <section class="card">
        <h2>Which markers arm</h2>
        <p class="note">${num(t.arm_markers_fired)} correction markers have ever matched a real
          prompt. The marker list is longer than this, and the rest are untested rather than
          proven. A marker that draws most of the armings is carrying the list, so read its
          sentences before you trust the total. The count is not hardcoded here, because a
          number in two places drifts.</p>
        <div id="c-arm"></div>
      </section>
      ${card('Corrections the user made', `Each arming with the sentence that matched and the
        lesson it repeats. A blank lesson means the ladder scored a first offence, which it also
        does when a stored lesson's trigger is too long for one sentence to cover.`,
        '<div id="t-arm"></div>')}
    </div>

    <div class="grid" style="margin-top:1rem">
      ${card('Contested fires', `Every contest with the sentence that triggered it. An apology
        <em>denial</em> does not record its sentence — only a contest does — so this is the only
        window onto the gate’s false-positive rate.`, '<div id="t-adj"></div>')}
    </div>`;

  stackedBars(document.getElementById('c-days'), audit.per_day, {
    x: 'day', keys: ['deny', 'comply', 'adjudication', 'would_deny'],
    colors: [S1, S3, S2, S4],
    names: ['deny', 'comply', 'contest', 'would deny (audit)'], yLabel: 'events',
  });
  document.getElementById('t-days').innerHTML = twin(table(audit.per_day, [
    { key: 'day', label: 'Day' },
    { key: 'deny', label: 'Deny', num: true },
    { key: 'comply', label: 'Comply', num: true },
    { key: 'adjudication', label: 'Contest', num: true },
    { key: 'would_deny', label: 'Would deny (audit)', num: true },
    { key: 'arm', label: 'Armed', num: true },
  ], { sortBy: 'day', desc: true }));

  barsH(document.getElementById('c-rules'), safeLabels(audit.rule_fires),
        { label: 'rule', value: 'fires' });
  barsH(document.getElementById('c-would'), safeLabels(audit.rule_would_fire || []),
        { label: 'rule', value: 'would_fire', colorFor: () => S4 });

  document.getElementById('t-rules').innerHTML = table(rules, [
    { key: 'name', label: 'Rule', render: (r) => `<span class="id">${esc(r.name || r.error)}</span>` },
    { key: 'mode', label: 'Mode', render: (r) => {
      if (r.error) return '—';
      return r.mode === 'audit' ? status('warn', 'audit') : status('good', 'enforcing');
    } },
    { key: 'enabled', label: 'State', render: (r) => (r.enabled
      ? status('good', 'enabled') : status('warn', 'disabled')) },
    { key: 'fires', label: 'Denied', num: true,
      render: (r) => {
        // An audit-mode rule cannot deny, so "never" would read as a defect.
        if (r.mode === 'audit') return '—';
        return r.fires === 0 ? status('warn', 'never') : num(r.fires);
      } },
    { key: 'would_fire', label: 'Would deny', num: true,
      render: (r) => (r.would_fire ? num(r.would_fire) : '—') },
    { key: 'bypass_scope', label: 'Bypass scope', render: (r) => `<code>${esc(r.bypass_scope)}</code>` },
  ], { sortBy: 'fires', desc: true });

  document.getElementById('t-tools').innerHTML = table(audit.tools_denied, [
    { key: 'tool', label: 'Tool' },
    { key: 'denials', label: 'Denials', num: true },
  ], { sortBy: 'denials', desc: true });

  barsH(document.getElementById('c-arm'), (audit.arm_markers || []).map(
    (r) => ({ ...r, marker: esc(r.marker) })), { label: 'marker', value: 'armings' });

  document.getElementById('t-arm').innerHTML = (audit.armings || []).length
    ? table(audit.armings, [
      { key: 'ts', label: 'When', render: (r) => esc(shortDate(r.ts)) },
      { key: 'flagged', label: 'What the user said', render: (r) => esc(r.flagged) },
      { key: 'marker', label: 'Marker', render: (r) => `<code>${esc(r.marker || '')}</code>` },
      { key: 'repeat_of', label: 'Repeats', render: (r) => (r.repeat_of
        ? `<a class="id" href="#/curate?lesson=${encodeURIComponent(r.repeat_of)}">${esc(r.repeat_of)}</a>`
        : status('good', 'first')) },
      { key: 'coverage', label: 'Coverage', num: true, render: (r) => pct(r.coverage, 0) },
    ], { sortBy: 'ts', desc: true })
    : '<div class="empty">No corrections recorded.</div>';

  document.getElementById('t-adj').innerHTML = audit.adjudications.length
    ? audit.adjudications.slice().reverse().map((a) => `<div class="entry">
        <div class="meta">
          <span>${esc(shortDate(a.ts))}</span>
          <span>${a.verdict === 'not_apology' ? status('warn', 'contested') : status('good', 'confirmed')}</span>
          <span>${esc(a.gate)} gate</span>
        </div>
        <div class="body"><b>flagged:</b> ${esc(a.flagged)}</div>
        <details class="twin"><summary>reasoning</summary>
          <div class="body">${esc(a.reasoning)}</div></details>
      </div>`).join('')
    : '<div class="empty">No contests recorded.</div>';
}

/* ============================================================ 5. GRAPH ==== */

async function graphView(main) {
  const [graph, sig, communities] = await Promise.all([
    api('/api/graph'), api('/api/signal'), api('/api/communities').catch(() => []),
  ]);
  const deadSet = new Set(sig.corpus.never_retrieved_ids);

  // The endpoint returns a MIXED graph — lessons, the categories they hang
  // under, workflows and workflow steps — and it repeats some ids. Both matter:
  // calling all 378 nodes "lessons" is wrong, and duplicate ids make d3's link
  // resolution ambiguous.
  const seen = new Set();
  const allNodes = [];
  for (const n of (graph.nodes || [])) {
    if (seen.has(n.id)) continue;
    seen.add(n.id);
    allNodes.push({ ...n, usage: n.usage ?? 0, dead: n.type === 'lesson' && deadSet.has(n.id) });
  }
  const allLinks = (graph.links || graph.edges || [])
    .map((l) => ({ source: l.source ?? l.from, target: l.target ?? l.to }))
    .filter((l) => seen.has(l.source) && seen.has(l.target));

  const counts = allNodes.reduce((m, n) => { m[n.type] = (m[n.type] || 0) + 1; return m; }, {});
  const dupes = (graph.nodes || []).length - allNodes.length;

  const degree = new Map();
  allLinks.forEach((l) => {
    degree.set(l.source, (degree.get(l.source) || 0) + 1);
    degree.set(l.target, (degree.get(l.target) || 0) + 1);
  });

  main.innerHTML = `
    ${head('Graph', `Not one kind of thing: ${num(counts.lesson || 0)} lessons,
      ${num(counts.category || 0)} categories, ${num(counts.workflow || 0)} workflows and
      ${num(counts.workflow_step || 0)} workflow steps, joined by ${num(allLinks.length)} edges.
      Only lessons that carry an edge appear — the corpus holds ${num(sig.corpus.lessons)}.
      Node size is retrieval count; grey nodes are lessons that have never surfaced.
      ${dupes ? `${dupes} duplicate node ids were collapsed.` : ''}`)}
    <div class="filters">
      <label>Show
        <select id="filter">
          <option value="all">everything</option>
          <option value="lesson">lessons only</option>
          <option value="dead">never-surfaced lessons</option>
          <option value="workflow">workflows and steps</option>
        </select>
      </label>
      <span class="spacer"></span>
      <span class="note">drag to move · scroll to zoom · click a node for its record</span>
    </div>
    <div class="grid cols-2">
      <section class="card span-2">
        <h2>Knowledge graph</h2>
        <div id="c-graph"></div>
        <div id="g-detail"></div>
      </section>
    </div>
    <div class="grid cols-2" style="margin-top:1rem">
      ${card('Communities', 'Detected clusters, largest first.', '<div id="t-comm"></div>')}
      ${card('Most connected', 'Hubs carry the most edges. Categories dominate by design — they are the spine lessons hang from.', '<div id="t-hubs"></div>')}
    </div>`;

  let stop = null;
  const paint = () => {
    const mode = document.getElementById('filter').value;
    let nodes = allNodes;
    if (mode === 'lesson') nodes = allNodes.filter((n) => n.type === 'lesson');
    if (mode === 'dead') nodes = allNodes.filter((n) => n.dead);
    if (mode === 'workflow') nodes = allNodes.filter((n) => n.type === 'workflow' || n.type === 'workflow_step');
    const keep = new Set(nodes.map((n) => n.id));
    const links = allLinks.filter((l) => keep.has(l.source) && keep.has(l.target)).map((l) => ({ ...l }));
    if (stop) stop();
    stop = forceGraph(document.getElementById('c-graph'),
      { nodes: nodes.map((n) => ({ ...n, usage_count: n.usage })), links },
      { onPick: (d) => {
        document.getElementById('g-detail').innerHTML = `<div class="callout">
          <b>${esc(d.id)}</b> <span class="pill">${esc(d.type)}</span><br>
          ${esc(d.label || '')} — ${num(d.usage ?? 0)} retrievals,
          ${num(degree.get(d.id) || 0)} edges${d.dead ? ' · never surfaced' : ''}</div>`;
      } });
  };
  document.getElementById('filter').addEventListener('change', paint);
  paint();

  document.getElementById('t-comm').innerHTML = table(
    (communities || []).map((c) => ({
      id: c.community_id || c.id,
      size: c.size ?? (c.members || c.member_ids || []).length,
      title: c.title || c.summary_title || '—',
    })),
    [{ key: 'id', label: 'Community', render: (r) => `<span class="id">${esc(r.id)}</span>` },
     { key: 'title', label: 'Summary' },
     { key: 'size', label: 'Lessons', num: true }],
    { sortBy: 'size', desc: true });

  document.getElementById('t-hubs').innerHTML = table(
    allNodes.map((n) => ({ id: n.id, type: n.type, edges: degree.get(n.id) || 0, usage: n.usage ?? 0 })),
    [{ key: 'id', label: 'Node', render: (r) => `<span class="id">${esc(r.id)}</span>` },
     { key: 'type', label: 'Kind', render: (r) => `<span class="pill">${esc(r.type)}</span>` },
     { key: 'edges', label: 'Edges', num: true },
     { key: 'usage', label: 'Retrievals', num: true }],
    { sortBy: 'edges', desc: true, max: 25 });

  return () => { if (stop) stop(); };
}

/* ============================================================== 6. REM ==== */

/* Net lines per calendar month. Summing unrelated repositories would mix
 * codebases, so the caller passes one project's commits. */
function byMonth(commits) {
  const buckets = new Map();
  for (const c of commits) {
    const month = (c.date || '').slice(0, 7);
    if (!month) continue;
    const row = buckets.get(month) || { month, added: 0, removed: 0, net: 0, commits: 0 };
    row.added += c.added; row.removed += c.removed; row.net += c.net; row.commits += 1;
    buckets.set(month, row);
  }
  return [...buckets.values()].sort((a, b) => a.month.localeCompare(b.month));
}

function medianOf(values) {
  if (!values.length) return 0;
  const s = [...values].sort((a, b) => a - b);
  const mid = s.length >> 1;
  return s.length % 2 ? s[mid] : Math.round((s[mid - 1] + s[mid]) / 2);
}

/* The code-size card. One project at a time, with its own selector: the REM
 * filter below picks a project to read a schedule for, and the two questions
 * are not the same one. */
function codeSize(size) {
  const pick = size.projects.map((p, i) =>
    `<option value="${i}">${esc(p.project)}</option>`).join('');
  return card('Net source growth',
    `Added minus removed per commit, so a change that cuts more than it writes reads below the
     line. Excludes ${size.excluded.map((g) => `<code>${esc(g)}</code>`).join(', ')}, which is the
     same list the <code>commit-diff-budget</code> gate does not count. Measured
     ${size.measured} of ${size.tracked} tracked projects; the rest have no path on this machine
     or are not git repositories.`,
    `<div class="filters"><label>Project <select id="sizeproj">${pick}</select></label>
       <span class="spacer"></span><span class="note" id="sizestat"></span></div>
     <div id="c-size"></div>`);
}

function drawCodeSize(size) {
  const el = document.getElementById('c-size');
  if (!el) return;
  const p = size.projects[Number(document.getElementById('sizeproj').value) || 0];
  const nets = p.commits.map((c) => c.net);
  const months = byMonth(p.commits);
  const lo = Math.min(0, ...months.map((m) => m.net));
  const hi = Math.max(0, ...months.map((m) => m.net));
  document.getElementById('sizestat').innerHTML =
    `${num(p.totals.commits)} commits, +${num(p.totals.added)} / -${num(p.totals.removed)},
     net ${p.totals.net > 0 ? '+' : ''}${num(p.totals.net)} ·
     median commit ${medianOf(nets) > 0 ? '+' : ''}${num(medianOf(nets))}`;
  lineChart(el, months, {
    x: 'month',
    y: 'net',
    yDomain: [lo * 1.1 || 0, hi * 1.1 || 1],
    yFormat: (v) => (v > 0 ? '+' : '') + num(Math.round(v)),
    label: 'net lines',
  });
}

async function rem(main) {
  const [rows, size, found] = await Promise.all([
    api('/api/rem/state'), api('/api/code-size'), api('/api/rem/findings'),
  ]);
  const overdue = rows.filter((r) => r.overdue);
  const projects = [...new Set(rows.map((r) => r.project))];

  main.innerHTML = `
    ${head('REM', `Maintenance schedule, and whether the code it maintains is growing. The cadence
      is per project. It follows that project's own session count, while the corpus a cycle
      maintains is global. Both halves matter, which is why every row carries its project's
      session count.`)}

    <div class="grid cols-4">
      ${tile({ label: 'Projects', value: num(projects.length) })}
      ${tile({ label: 'Overdue', value: num(overdue.length),
               sub: overdue.length ? 'past next_due_session' : 'nothing past due' })}
      ${tile({ label: 'Never run', value: num(rows.filter((r) => r.never_run).length),
               sub: 'no row on this project’s clock' })}
      ${tile({ label: 'Open findings', value: `<span id="found-n">${num(found.total)}</span>`,
               sub: found.total ? 'from the last run of each operation' : 'nothing outstanding' })}
    </div>

    <div class="filters" style="margin-top:1rem">
      <label>Project
        <select id="proj"><option value="">all</option>
          ${projects.map((p) => `<option>${esc(p)}</option>`).join('')}</select>
      </label>
      <label><input id="onlyOverdue" type="checkbox"> overdue only</label>
      <span class="spacer"></span>
      <span class="note">a “never run” row is the truth, not a gap: REM has never been scheduled on that clock</span>
    </div>

    <div class="grid" style="margin-top:1rem">
      ${size.projects.length ? codeSize(size)
        : card('Net source growth', '', '<div class="empty">No tracked project on this machine is a git repository.</div>')}
    </div>

    <div class="grid" style="margin-top:1rem">
      ${card('What the last cycle found',
        `Worst first. A run used to keep only how many findings it had, so a cycle that found 105
         unused lessons recommended a fix for each and then discarded every one. The next run found
         the same 105 again. Each run now replaces its own rows, so this is the state of the corpus
         now and not a log: the same unused lesson found in four cycles is one problem.
         Apply performs the recommendation. A link is one edge and nothing else, so it applies
         here; a merge deletes a lesson, so it opens both in the editor instead. A trigger needs
         words a person writes, so it only offers Edit. Dismiss records the judgement that nothing
         is wrong, which is the only other way a row leaves this table.`,
        '<div id="t-found"></div>')}
    </div>

    <div class="grid">${card('Schedule', '', '<div id="t-rem"></div>')}</div>`;

  if (size.projects.length) {
    document.getElementById('sizeproj')
      .addEventListener('change', () => drawCodeSize(size));
    drawCodeSize(size);
  }

  const cols = [
    { key: 'project', label: 'Project' },
    { key: 'session_count', label: 'Session', num: true },
    { key: 'operation', label: 'Operation', render: (r) => `<span class="id">${esc(r.operation)}</span>` },
    { key: 'strategy', label: 'Strategy', render: (r) => `<span class="pill">${esc(r.strategy)}</span>` },
    { key: 'last_run_session', label: 'Last run', num: true,
      render: (r) => (r.last_run_session ?? '—') },
    { key: 'next_due_session', label: 'Next due', num: true,
      render: (r) => (r.next_due_session ?? '—') },
    { key: 'overdue', label: 'State',
      render: (r) => (r.overdue ? status('bad', 'overdue')
        : r.never_run ? status('warn', 'never run') : status('good', 'current')) },
  ];

  /* Every lesson a finding names, so the row can open it.
   * A finding used to name two ids and give no way to reach either: you read
   * them here, remembered them, switched to Curate and searched by hand. */
  const findingLessons = (f) => {
    const m = f.metadata || {};
    return [m.lesson_id, m.lesson_a, m.lesson_b].filter(Boolean);
  };

  /* Which of a duplicate pair a merge keeps: the more used one, because that
   * is the wording retrieval has been handing people. Both ids are in the
   * label, so the choice is visible before the click. */
  const keeper = (m) => ((m.usage_b ?? 0) > (m.usage_a ?? 0)
    ? [m.lesson_b, m.lesson_a] : [m.lesson_a, m.lesson_b]);

  const applyCell = (r) => {
    const m = r.metadata || {};
    if (r.operation === 'duplicate_detection' && m.lesson_a && m.lesson_b) {
      const [keep, drop] = keeper(m);
      return `<a class="ghost" href="#/curate?lesson=${encodeURIComponent(keep)}`
        + `&absorb=${encodeURIComponent(drop)}">Merge into ${esc(keep)}</a>`;
    }
    const first = (m.proposed_links || [])[0];
    return first
      ? `<button class="ghost" type="button" data-link="${r.id}">Link to ${esc(first.target_id)}</button>`
      : '—';
  };

  const foundCols = [
    { key: 'operation', label: 'Operation',
      render: (r) => `<span class="pill">${esc(r.operation)}</span>` },
    { key: 'title', label: 'Finding' },
    { key: 'action', label: 'Recommended',
      render: (r) => (r.recommended
        ? `<span class="id">${esc(r.recommended.label)}</span>` : '—') },
    { key: 'apply', label: 'Apply', render: applyCell },
    { key: 'open', label: 'Edit',
      render: (r) => (findingLessons(r).map((id) =>
        `<a href="#/curate?lesson=${encodeURIComponent(id)}">${esc(id)}</a>`)
        .join(' · ') || '—') },
    { key: 'dismiss', label: '',
      render: (r) => `<button class="ghost" type="button" data-dismiss="${r.id}">Dismiss</button>` },
  ];

  const draw = () => {
    const p = document.getElementById('proj').value;
    const only = document.getElementById('onlyOverdue').checked;
    const filtered = rows.filter((r) => (!p || r.project === p) && (!only || r.overdue));
    wireSort(null, filtered, cols, document.getElementById('t-rem'),
      { sortBy: 'overdue', desc: true });

    // Findings keep the order the operation ranked them in, so this table is
    // deliberately not sorted by default: worst first is the whole point.
    const mine = found.findings.filter((f) => !p || f.project === p);
    wireSort(null, mine, foundCols, document.getElementById('t-found'), { max: 40 });
  };
  document.getElementById('proj').addEventListener('change', draw);
  document.getElementById('onlyOverdue').addEventListener('change', draw);

  /* Delegated, because sorting repaints the table and would drop handlers
   * bound to the buttons themselves. */
  document.getElementById('t-found').addEventListener('click', async (ev) => {
    const btn = ev.target.closest('[data-link],[data-dismiss]');
    if (!btn) return;
    const id = Number(btn.dataset.link || btn.dataset.dismiss);
    const row = found.findings.find((f) => f.id === id);
    if (!row) return;
    btn.disabled = true;
    const label = btn.textContent;
    btn.textContent = 'working…';
    try {
      if (btn.dataset.link) {
        const link = (row.metadata.proposed_links || [])[0];
        await writeJSON(`/api/lessons/${encodeURIComponent(link.source_id)}/links`, 'POST',
          { target: link.target_id, type: link.relationship_type || 'related' });
      }
      // The row goes only after the act it describes succeeded. A failed link
      // leaves the finding on the board, which is the honest state.
      await writeJSON(`/api/rem/findings/${id}`, 'DELETE');
      found.findings = found.findings.filter((f) => f.id !== id);
      found.total -= 1;
      document.getElementById('found-n').textContent = num(found.total);
      draw();
    } catch (err) {
      btn.disabled = false;
      btn.textContent = label;
      window.alert(err.message.slice(0, 300));
    }
  });
  draw();
}

/* ========================================================== 7. JOURNAL ==== */

async function journal(main) {
  const entries = await api('/api/soliloquies?limit=60');
  main.innerHTML = `
    ${head('Journal', `The soliloquy record — what the agent wrote to its future self at session
      close. Stored globally, one continuous voice across projects. ${num(entries.length)} most
      recent entries; this is the only surface that shows them.`)}
    <div class="filters">
      <label>Search <input id="jq" type="search" placeholder="text, project or mood"></label>
      <span class="spacer"></span><span class="note" id="jcount"></span>
    </div>
    <div class="grid">${card('Entries', '', '<div id="j-list"></div>')}</div>`;

  const search = document.getElementById('jq');
  const draw = () => {
    const n = search.value.trim().toLowerCase();
    const rows = entries.filter((e) => !n
      || (e.content || '').toLowerCase().includes(n)
      || (e.project || '').toLowerCase().includes(n)
      || (e.mood || '').toLowerCase().includes(n));
    document.getElementById('jcount').textContent = `${rows.length} of ${entries.length}`;
    document.getElementById('j-list').innerHTML = rows.length ? rows.map((e) => `<div class="entry">
      <div class="meta">
        <span>${shortDate(e.timestamp)}</span>
        <span>session ${e.session_number ?? '—'}</span>
        <span>${e.project ? esc(e.project) : '<em>untagged</em>'}</span>
        ${e.mood ? `<span class="pill">${esc(e.mood)}</span>` : ''}
      </div>
      ${e.content.length > 520
        ? `<details class="twin"><summary>${esc(e.content.slice(0, 220))}…</summary>
             <div class="body">${esc(e.content)}</div></details>`
        : `<div class="body">${esc(e.content)}</div>`}
    </div>`).join('') : '<div class="empty">Nothing matches.</div>';
  };
  search.addEventListener('input', draw);
  draw();
}

/* ========================================================== 8. CURATE ===== */
/* The authoring surface. The read-only views tell you which lessons are dead
 * weight or force-fed; this is where you act on that without leaving the app. */

async function writeJSON(path, method, body) {
  const res = await fetch(path, {
    method,
    headers: { 'content-type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await res.text();
  if (!res.ok) throw new Error(text.slice(0, 300) || `${method} ${path} → ${res.status}`);
  return text ? JSON.parse(text) : {};
}

async function curate(main, params = {}) {
  const [effect, intents] = await Promise.all([
    api('/api/effectiveness', { fresh: true }),
    api('/api/intent-config', { fresh: true }).catch(() => ({ intents: [] })),
  ]);
  const intentList = intents.intents || intents || [];

  main.innerHTML = `
    ${head('Curate', `Edit what the other views expose. Changes here write straight through to
      <code>lessons.db</code> and <code>intent_config.json</code> — the same files the MCP tools
      and the hooks read, so a change lands on the next query, not the next restart.`)}
    <div class="filters">
      <label>Find lesson <input id="cq" type="search" placeholder="id, trigger or tag"
        value="${esc(params.lesson || '')}"></label>
      <span class="spacer"></span><span class="note" id="ccount"></span>
    </div>
    <div class="grid cols-2">
      ${card('Lessons', 'Click a row to load it into the editor.', '<div id="c-list"></div>')}
      ${card('Editor', '', '<div id="c-edit"><div class="empty">Select a lesson.</div></div>')}
    </div>
    <div class="grid" style="margin-top:1rem">
      ${card('Intents', `The routing config as data. Compiling writes a SKILL.md and changes
        nothing else — the intent stays the source of truth.`, '<div id="c-intents"></div>')}
    </div>`;

  const list = document.getElementById('c-list');
  const editor = document.getElementById('c-edit');
  const search = document.getElementById('cq');

  /* `target:type` pairs, so saving one link cannot silently downgrade another
   * from prerequisite to related. A bare id means related. */
  const parseLinks = (text) => text.split(',').map((x) => x.trim()).filter(Boolean)
    .map((pair) => {
      const [target, type] = pair.split(':').map((x) => x.trim());
      return { target, type: type || 'related' };
    }).filter((r) => r.target);

  const paintList = () => {
    const n = search.value.trim().toLowerCase();
    const rows = effect.filter((r) => !n || r.id.toLowerCase().includes(n)
      || (r.trigger || '').toLowerCase().includes(n)
      || (r.tags || []).some((tg) => tg.toLowerCase().includes(n)));
    document.getElementById('ccount').textContent = `${rows.length} of ${effect.length}`;
    list.innerHTML = table(rows, [
      { key: 'id', label: 'Lesson', render: (r) => `<span class="id">${esc(r.id)}</span>` },
      { key: 'matched', label: 'Matched', num: true },
      { key: 'bridged', label: 'Appended', num: true },
    ], { sortBy: 'matched', desc: true, max: 200 });
    list.querySelectorAll('tbody tr').forEach((tr, i) => {
      tr.style.cursor = 'pointer';
      tr.addEventListener('click', () => load(rows[i].id));
    });
  };

  const load = async (id) => {
    const lesson = await api(`/api/lessons/${encodeURIComponent(id)}`, { fresh: true });
    if (!lesson) { editor.innerHTML = '<div class="empty">Lesson not found.</div>'; return; }
    editor.innerHTML = `
      <div class="entry">
        <div class="meta"><span class="id">${esc(lesson.id)}</span>
          <span>v${lesson.version ?? 1}</span>
          <span>used ${num(lesson.usage_count ?? 0)}</span></div>
      </div>
      <label class="note">Trigger — when it applies</label>
      <textarea id="f-trigger" rows="2">${esc(lesson.trigger || '')}</textarea>
      <label class="note">Action — what to do</label>
      <textarea id="f-action" rows="4">${esc(lesson.action || '')}</textarea>
      <label class="note">Rationale — why</label>
      <textarea id="f-rationale" rows="3">${esc(lesson.rationale || '')}</textarea>
      <label class="note">Tags — comma separated</label>
      <input id="f-tags" type="text" value="${esc((lesson.tags || []).join(', '))}">
      <label class="note">Links — <code>target:type</code>, comma separated. A lesson with no
        links is invisible to the community bridge, which is what a REM
        <code>link_suggestions</code> finding means.</label>
      <input id="f-links" type="text" value="${esc((lesson.relationships || [])
        .map((r) => `${r.target}:${r.type || 'related'}`).join(', '))}">
      <div style="display:flex;gap:0.5rem;margin-top:0.75rem;align-items:center">
        <button class="ghost" id="f-save" type="button">Save</button>
        <button class="ghost" id="f-del" type="button">Delete</button>
        <span class="note" id="f-msg"></span>
      </div>`;
    const msg = document.getElementById('f-msg');
    document.getElementById('f-save').addEventListener('click', async () => {
      msg.textContent = 'saving…';
      try {
        await writeJSON(`/api/lessons/${encodeURIComponent(lesson.id)}`, 'PUT', {
          trigger: document.getElementById('f-trigger').value,
          action: document.getElementById('f-action').value,
          rationale: document.getElementById('f-rationale').value,
          tags: document.getElementById('f-tags').value.split(',').map((x) => x.trim()).filter(Boolean),
          relationships: parseLinks(document.getElementById('f-links').value),
        });
        msg.innerHTML = status('good', 'saved');
      } catch (err) { msg.innerHTML = status('bad', err.message.slice(0, 120)); }
    });
    document.getElementById('f-del').addEventListener('click', async () => {
      if (await removeLesson(lesson.id, msg)) {
        editor.innerHTML = '<div class="empty">Deleted. Select another lesson.</div>';
      }
    });
    if (params.absorb && params.absorb !== lesson.id) await mergePanel(lesson, params.absorb);
  };

  /* A lesson deleted here is gone from SQLite, Qdrant and the graph, so it asks
   * first. Nothing else in this app destroys anything. The merge panel deletes
   * the lesson it folded in, so this is shared rather than written twice. */
  const removeLesson = async (id, msgEl) => {
    if (!window.confirm(`Delete ${id} from all three stores? This cannot be undone.`)) return false;
    msgEl.textContent = 'deleting…';
    try {
      await writeJSON(`/api/lessons/${encodeURIComponent(id)}`, 'DELETE');
      msgEl.innerHTML = status('good', `deleted ${id}`);
      return true;
    } catch (err) {
      msgEl.innerHTML = status('bad', err.message.slice(0, 120));
      return false;
    }
  };

  /* Add the words the other trigger has and this one lacks, keeping the
   * phrasing of both. A merged trigger has to answer to everything either
   * lesson answered to, or the merge loses retrieval. */
  const unionTrigger = (keep, drop) => {
    const have = keep.toLowerCase();
    const extra = drop.split(',').map((x) => x.trim())
      .filter((part) => part && !have.includes(part.toLowerCase()));
    return extra.length ? `${keep.replace(/,\s*$/, '')}, ${extra.join(', ')}` : keep;
  };

  /* Both lessons of a duplicate pair, on one screen.
   *
   * Applying a REM duplicate_detection finding lands here. The merge is not a
   * button in the REM view because it deletes a lesson, and two lessons can
   * share every trigger word while stating two different rules: deleting one
   * blind loses the rule. So the trigger arrives pre-filled with both, the
   * other lesson's action is on screen to fold in, and the delete is a
   * separate click after the save. */
  const mergePanel = async (keep, dropId) => {
    const other = await api(`/api/lessons/${encodeURIComponent(dropId)}`, { fresh: true });
    if (!other) return;
    const trigger = document.getElementById('f-trigger');
    trigger.value = unionTrigger(keep.trigger || '', other.trigger || '');
    editor.insertAdjacentHTML('afterbegin', `
      <div class="card" style="margin-bottom:0.75rem">
        <p class="note">Merging <span class="id">${esc(other.id)}</span> into
          <span class="id">${esc(keep.id)}</span>. The trigger below already carries both
          sets of words. Fold in anything this action says that the one you keep does not,
          save, then delete it. Used ${num(other.usage_count ?? 0)} times, v${other.version ?? 1}.</p>
        <label class="note">Its trigger</label>
        <textarea rows="2" readonly>${esc(other.trigger || '')}</textarea>
        <label class="note">Its action</label>
        <textarea id="m-action" rows="5" readonly>${esc(other.action || '')}</textarea>
        <div style="display:flex;gap:0.5rem;margin-top:0.5rem;align-items:center">
          <button class="ghost" id="m-fold" type="button">Append this action below</button>
          <button class="ghost" id="m-del" type="button">Delete ${esc(other.id)}</button>
          <span class="note" id="m-msg"></span>
        </div>
      </div>`);
    const mmsg = document.getElementById('m-msg');
    document.getElementById('m-fold').addEventListener('click', () => {
      const action = document.getElementById('f-action');
      action.value = `${action.value.trimEnd()}\n\n${other.action || ''}`.trim();
      mmsg.innerHTML = status('warn', 'appended, not saved — edit it, then Save');
    });
    document.getElementById('m-del').addEventListener('click', async () => {
      if (await removeLesson(other.id, mmsg)) {
        document.getElementById('m-fold').disabled = true;
        document.getElementById('m-del').disabled = true;
      }
    });
  };

  if (params.lesson) load(params.lesson);

  document.getElementById('c-intents').innerHTML = table(intentList, [
    { key: 'name', label: 'Intent', render: (r) => `<span class="id">${esc(r.name)}</span>` },
    { key: 'description', label: 'Description' },
    { key: 'action', label: 'Action' },
    { key: 'tags', label: 'Tags', render: (r) => (r.tags || []).length },
    { key: 'compile', label: '', render: (r) =>
      `<button class="ghost" data-compile="${esc(r.name)}" type="button">Compile skill</button>` },
  ]);
  document.getElementById('c-intents').querySelectorAll('[data-compile]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const name = btn.dataset.compile;
      btn.textContent = 'compiling…';
      try {
        const out = await writeJSON(`/api/intent-config/intents/${encodeURIComponent(name)}/compile`, 'POST', {});
        btn.textContent = out.path ? 'compiled' : 'done';
      } catch (err) { btn.textContent = err.message.slice(0, 40); }
    });
  });

  search.addEventListener('input', paintList);
  paintList();
}

/* ============================================================= registry === */

export const VIEWS = [
  { id: 'signal', title: 'Signal', render: signal },
  { id: 'retrieval', title: 'Retrieval', render: retrieval },
  { id: 'lessons', title: 'Effectiveness', render: effectiveness },
  { id: 'enforcement', title: 'Enforcement', render: enforcement },
  { id: 'graph', title: 'Graph', render: graphView },
  { id: 'rem', title: 'REM', render: rem },
  { id: 'journal', title: 'Journal', render: journal },
  { id: 'curate', title: 'Curate', render: curate },
];
