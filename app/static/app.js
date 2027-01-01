const $ = (id) => document.getElementById(id);
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const states = {
  queued: "排队中",
  running: "抽取中",
  review: "待复核",
  failed: "失败",
  approved: "已入库",
  rejected: "已退回",
};
const names = {
  rules: "标签规则",
  base: "Qwen2.5 基座",
  adapter: "Qwen2.5 + LoRA",
  hybrid: "规则分流 + LoRA",
};
let cfg,
  job,
  active,
  timer,
  page,
  toastTimer,
  batch = false,
  token,
  nonce = 0;
async function api(path, data, key) {
  const r = await fetch(
    "/api/" + path,
    data
      ? {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            ...(key ? { "Idempotency-Key": key } : {}),
          },
          body: JSON.stringify(data),
        }
      : {},
  );
  const body = await r.json();
  if (!r.ok)
    throw Error(
      typeof body.detail === "string"
        ? body.detail
        : "请检查类目、文本长度和导入格式",
    );
  return body;
}
function toast(msg) {
  const el = $("toast");
  ($("create").open ? $("import") : document.body).append(el);
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.hidden = true), 4200);
}
const guard =
  (fn) =>
  async (...args) => {
    try {
      await fn(...args);
    } catch (e) {
      toast(e.message);
    }
  };
const status = (s) => '<span class="status ' + s + '">' + states[s] + "</span>";
const stamp = (sec) =>
  new Date(sec * 1000).toLocaleString("zh-CN", { hour12: false });
function icon(cat) {
  const [bg, color, d] = {
    杯壶: [
      "#dcefe5",
      "#36745d",
      '<rect x="13" y="9" width="20" height="34" rx="5"/><rect x="12" y="4" width="22" height="9" rx="3"/><path d="M17 18v18M18 8h10" stroke="#fff" opacity=".65"/>',
    ],
    服饰: [
      "#f7ebdd",
      "#b97b48",
      '<path d="M16 7 4 13l4 12 6-3v19h20V22l6 3 4-12L32 7q-8 10-16 0Z"/><path d="m16 7 3 10 5-4 5 4 3-10M24 13v27" fill="none" stroke="#fff"/>',
    ],
    数码: [
      "#e7ecfa",
      "#637ab5",
      '<path d="M15 17V6m10 11V6" stroke-width="4"/><rect x="7" y="16" width="29" height="26" rx="6"/><path d="M15 30h14m-14 5h8" stroke="#fff" stroke-width="3"/>',
    ],
  }[cat];
  return (
    '<span class="icon" style="background:' +
    bg +
    '"><svg viewBox="0 0 48 48" fill="' +
    color +
    '" stroke="' +
    color +
    '" stroke-width="1.5">' +
    d +
    "</svg></span>"
  );
}
function mode(m) {
  clearImport();
  batch = m;
  $("batch").hidden = !m;
  $("one").hidden = m;
  $("many").classList.toggle("active", m);
  $("single").classList.toggle("active", !m);
  $("input").maxLength = m ? 500000 : 2400;
  $("input").value = "";
  $("file").value = "";
  $("input").placeholder = m
    ? '[{"category":"杯壶","text":"商品名称：…"}]'
    : "粘贴商品描述、规格参数与售价…";
  $("help").textContent = m
    ? "每条资料最多 2400 字。"
    : "每次一件商品，最多 2400 字。支持分号或换行分隔。";
}
function openForm(m = false, sample = false) {
  mode(m);
  if (sample) $("samples").click();
  $("create").showModal();
}
$("new").onclick = () => openForm();
$("single").onclick = () => mode(false);
$("many").onclick = () => mode(true);
$("sample").onclick = () => {
  $("input").value = cfg.examples.find(
    (x) => x.category === $("category").value,
  ).text;
};
$("samples").onclick = () => {
  clearImport();
  $("file").value = "";
  $("input").value = JSON.stringify(cfg.examples, null, 2);
};
// Keep input untouched. Decisions apply only to this preview and its source.
const repeatChoices = new Map();
function duplicatePreview(data, box, lines) {
  const pending = [], removed = new Set();
  const panel = document.createElement("section");
  panel.id = "repeated";
  panel.innerHTML = `<strong>${data.duplicates.length} 组同类目重复资料</strong>
    <p>按模型读取的原文比对。每组可保留全部，或只提交首条。不会改动输入框。</p>`;
  const summary = document.createElement("strong");
  summary.id = "import-count";
  function collect() {
    removed.clear();
    pending.length = 0;
    for (const {indices} of data.duplicates) {
      const choice = repeatChoices.get(indices.join(","));
      if (choice === "first") indices.slice(1).forEach(i => removed.add(i));
      else if (choice !== "all") pending.push(indices[0]);
    }
    summary.textContent = pending.length ? "还有 " + pending.length + " 组待选择，整批未提交" :
      "将提交 " + (data.total - removed.size) + " 条 · 跳过 " + removed.size + " 条";
  }
  for (const [n, group] of data.duplicates.entries()) {
    const row = document.createElement("article");
    const key = group.indices.join(",");
    const category = data.items[group.indices[0]].category;
    row.innerHTML = `<b>${esc(category)} · ${group.identical ? "原文相同" : "规范化后相同"}</b>
      <nav aria-label="第 ${n+1} 组位置"></nav>
      <select aria-label="第 ${n+1} 组处理方式">
        <option value="">请选择处理方式</option><option value="all">保留全部 ${group.indices.length} 条</option>
        <option value="first">仅保留第 ${group.positions[0]} ${lines ? "行":"条"}</option>
      </select>`;
    const select = row.querySelector("select");
    select.value = repeatChoices.get(key) || "";
    select.onchange = () => {
      repeatChoices.set(key, select.value);
      collect();
    };
    for (const position of group.positions) {
      const el = document.createElement(lines ? "button" : "span");
      el.textContent = "第 " + position + (lines ? " 行":" 条");
      if (lines) {
        el.type = "button";
        el.className = "text";
        el.onclick = () => selectImportLine(position);
      }
      row.querySelector("nav").append(el);
    }
    panel.append(row);
  }
  collect();
  box.append(summary,panel);
  return pending.length ? null : data.items.filter((_,i) => !removed.has(i));
}
let importRevision = 0;
function clearImport() {
  importRevision++;
  repeatChoices.clear();
  $("import-result").hidden = true;
  $("import-result").replaceChildren();
}
$("input").addEventListener("input", clearImport);
$("create").addEventListener("close", clearImport);
$("file").onchange = guard(async (e) => {
  const f = e.target.files[0];
  if (!f) return;
  clearImport();
  const revision = importRevision;
  $("input").value = "";
  if (f.size > 600000) throw Error("文件超过 600 KB，请分批导入");
  const bytes = await f.arrayBuffer();
  if (revision !== importRevision) return;
  try {
    $("input").value = new TextDecoder("utf-8", {fatal:true}).decode(bytes);
  } catch {
    throw Error("请将资料保存为 UTF-8 文件后重试");
  }
});
function selectImportLine(line) {
  const input = $("input");
  const rows = input.value.split("\n");
  const start = rows.slice(0, line - 1).reduce((n, row) => n + row.length + 1, 0);
  input.focus();
  input.setSelectionRange(start, start + rows[line-1].length);
}
async function checkImport() {
  const source = $("input").value, revision = importRevision;
  const data = await api("import-check", {source});
  if (!batch || !$("create").open || revision !== importRevision || source !== $("input").value)
    return null;
  const box = $("import-result");
  const lines = data.format === "JSONL";
  box.hidden = false;
  box.classList.toggle("invalid", !!data.issues.length);
  box.replaceChildren();
  box.scrollTop = 0;
  const title = document.createElement("strong");
  box.append(title);
  if (!data.issues.length) {
    const distribution = Object.entries(data.counts).map(([k,v]) => k + " " + v).join(" · ");
    title.textContent = data.format + " · " + data.total + " 条通过格式检查";
    box.append(distribution);
    if (data.duplicates?.length) return duplicatePreview(data, box, lines);
    return data.items;
  }
  title.textContent = data.format + " · " + data.issues.length + " 处问题，整批未提交";
  for (const {at,reason} of data.issues) {
    const row = document.createElement("div");
    if (at) {
      const pos = document.createElement(lines ? "button" : "b");
      pos.textContent = "第 " + at + (lines ? " 行" : " 条");
      if (lines) {
        pos.type = "button";
        pos.className = "text";
        pos.onclick = () => selectImportLine(at);
      }
      row.append(pos);
    }
    row.append(reason);
    box.append(row);
  }
  return null;
}
$("check-import").onclick = guard(checkImport);
document
  .querySelectorAll("[data-close]")
  .forEach((el) => (el.onclick = () => el.closest("dialog").close()));
$("import").onsubmit = guard(async (e) => {
  e.preventDefault();
  if ($("submit").disabled) return;
  $("submit").disabled = true;
  try {
    const items = batch
      ? await checkImport()
      : [{ category: $("category").value, text: $("input").value.trim() }];
    if (!items) return;
    const digest = JSON.stringify(items);
    if (!token || token.digest !== digest)
      token = { digest, id: crypto.randomUUID() };
    const data = await api("jobs", { items }, token.id);
    token = null;
    $("create").close();
    await show("desk", data.id);
  } finally {
    $("submit").disabled = false;
  }
});
const reviewLabels = {
  edited: "修改入库", unchanged: "原样入库", manual: "手工补录",
  rejected: "已退回", open: "待处理",
};
let summaryURL;
const summaryDialog = $("summary-dialog");
summaryDialog.onclose = () => {
  $("summary-title").textContent = "复核小结";
  URL.revokeObjectURL(summaryURL);
  $("summary-body").replaceChildren();
};
$("summary").onclick = guard(async () => {
  const visit = nonce, id = job.id;
  const data = await api("jobs/" + id + "/summary");
  if (visit !== nonce || job?.id !== id || document.querySelector("dialog[open]")) return;

  // Export the exact snapshot on screen, even if another reviewer is still working.
  summaryURL = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], {type:"application/json"}));
  const rate = data.comparable ? (data.edit_rate * 100).toFixed(1) + "%" : "暂无可比记录";
  const fields = Object.entries(data.fields);
  const steps = {confirm:"逐项确认",boundary:"核实品牌分界",missing:"补必填项",
    conflict:"核对冲突",inspect:"检查异常",retry:"可重试",manual:"手工处理",waiting:"等待抽取"};
  const pending = Object.entries(data.pending).filter(([,n]) => n);
  $("summary-body").innerHTML = `
    <p class="muted">批次 #${esc(id.slice(0,8))}　·　共 ${data.total} 件　·　已入库 ${data.approved} 件</p>
    <div class="review-indicator"><strong>入库修改率　${rate}</strong>
      <p>${data.counts.edited} 件修改 / ${data.comparable} 件有抽取候选的入库商品。手工补录另计。</p>
    </div>
    <p>按复核前后保留的原文片段比较，仅反映人工修改情况。重新打开可更新统计。</p>
    ${data.counts.rejected ? '<button id="track-returns">核对补交与整批导出 →</button>' : ""}
    ${pending.length ? `<section class="pending-review">
      <b>待处理 · ${data.counts.open} 件</b>
      <p>按抽取时的首要问题分组，不含未提交草稿。点选一组查看，再点一次取消。</p>
      <div>${pending.map(([key,n]) => `<button type="button" data-step="${key}" aria-pressed="false">${steps[key]} · ${n}</button>`).join("")}</div>
    </section>` : ""}
    <div class="review-filters">
      <label>处理结果<select id="summary-kind">
        <option value="">全部结果（${data.total}）</option>
        ${Object.entries(reviewLabels).map(([key,title]) =>
          `<option value="${key}">${title}（${data.counts[key]}）</option>`).join("")}
      </select></label>
      <label>改动字段<select id="summary-field">
        <option value="">不限字段</option>
        ${fields.map(([field,count]) => `<option value="${esc(field)}">${esc(field)}（${count}）</option>`).join("")}
      </select></label>
    </div>
    <div id="summary-rows" aria-live="polite"></div>
    <a class="link" href="${summaryURL}" download="review-${esc(id)}.json">下载本次小结 JSON ↓</a>
    ${data.total && data.total === data.approved ? evidenceLink(id) : ""}`;
  if ($("track-returns")) $("track-returns").onclick = () => trackReturns(id);
  let step = "";
  const labels = {added:"补充",removed:"清空",changed:"替换"};
  function draw() {
    const kind = $("summary-kind").value, field = $("summary-field").value;
    for (const button of $("summary-body").querySelectorAll("[data-step]"))
      button.setAttribute("aria-pressed", String(step === button.dataset.step));
    const rows = data.rows.filter(row => (!step || row.next_review === step) &&
      (!kind || row.kind === kind) &&
      (!field || Object.values(row.changes).some(keys => keys.includes(field))));
    $("summary-rows").innerHTML = rows.map(row => {
      const edits = Object.entries(row.changes).filter(([,list]) => list.length)
        .map(([key,list]) => labels[key] + " " + list.join("、")).join(" · ");
      const info = row.kind === "open" ? states[row.status] : reviewLabels[row.kind];
      const todo = row.next_review ? [steps[row.next_review], ...row.attention].join(" · ") : "";
      return `<button type="button" data-item="${row.id}">
        <span><b>${row.position}　${esc(row.category)} · ${esc(info)}</b>
        <small>${esc([names[row.model],todo,edits].filter(Boolean).join("　"))}</small></span>查看 →</button>`;
    }).join("") || "<p>没有符合条件的商品</p>";
  }
  $("summary-kind").onchange = $("summary-field").onchange = () => {
    step = "";
    draw();
  };
  for (const btn of $("summary-body").querySelectorAll("[data-step]")) {
    btn.onclick = () => {
      step = step === btn.dataset.step ? "" : btn.dataset.step;
      $("summary-kind").value = step ? "open" : "";
      $("summary-field").value = "";
      draw();
    };
  }
  $("summary-rows").onclick = guard(async event => {
    const button = event.target.closest("[data-item]");
    if (!button) return;
    summaryDialog.close();
    await show("desk", id, Number(button.dataset.item));
  });
  draw();
  summaryDialog.showModal();
});

function evidenceLink(id) {
  return `<aside class="bundle">
    <a class="link" download href="/api/jobs/${esc(id)}/evidence">下载入库证据 JSON ↓</a>
    <p>含供应商资料、历次退回原因和最终字段出处，仅供内部复核。</p>
  </aside>`;
}

async function trackReturns(id) {
  const button = $("track-returns");
  button.disabled = true;
  let data;
  try {
    data = await api("jobs/" + id + "/reconciliation");
  } catch (e) {
    button.disabled = false;
    button.textContent = "查询失败，点击重试";
    return;
  }
  if (!summaryDialog.open || !button.isConnected || job?.id !== id) return;
  $("summary-title").textContent = "补交核对";
  $("summary-body").innerHTML = `
    <p class="muted">从批次 #${esc(id.slice(0,8))} 开始，按原顺序追踪每件商品。</p>
    <div class="review-indicator ${data.complete ? "" : "waiting"}">
      <strong>已入库 ${data.approved} / ${data.total} 件</strong>
      <p>${data.complete ? "全部齐备。整批导出包含每件商品最后入库的版本，并附原条目编号。" :
        "还有 " + (data.total-data.approved) + " 件未入库。点击对应行处理，全部入库后可整批导出。"}</p>
    </div>
    <div id="summary-rows">${data.rows.map(row =>
      `<button type="button" data-job="${esc(row.job)}" data-item="${row.id}">
        <span><b>${row.position}　${esc(row.category)} · ${esc(states[row.status])}</b>
        <small>${row.depth ? "补交 " + row.depth + " 次" : "原件"} · 批次 #${esc(row.job.slice(0,8))}</small></span>查看 →</button>`).join("")}
    </div>
    ${data.complete ? `<div class="row">整批导出 ${["csv","json"].map(fmt =>
      `<a class="link" download href="/api/jobs/${id}/export?scope=resolved&format=${fmt}">${fmt.toUpperCase()} ↓</a>`).join("")}</div>` : ""}
    ${data.complete ? evidenceLink(id) : ""}
    <p>核对结果不改变原批次的退回记录。重新打开可更新进度。</p>`;
  $("summary-rows").onclick = guard(async event => {
    const row = event.target.closest("[data-item]");
    if (!row) return;
    summaryDialog.close();
    await show("desk", row.dataset.job, Number(row.dataset.item));
  });
  summaryDialog.scrollTop = 0;
  $("summary-rows").querySelector("button").focus({preventScroll:true});
}

$("export").onclick = () => {
  $("links").innerHTML = ["csv", "json"]
    .map(
      (fmt) =>
        '<a class="link" download href="/api/jobs/' +
        job.id +
        "/export?format=" +
        fmt +
        '">' +
        fmt.toUpperCase() +
        " ↓</a>",
    )
    .join("");
  $("download").showModal();
};
let historyVisit = 0;
let cursors = [null];
let queryState = {state: "all", q: ""};
async function showHistory(steps = cursors, criteria = queryState) {
  const ticket = ++historyVisit, visit = nonce;
  // Never overwrite typing that happened while an earlier query was in flight.
  $("job-filter").value = criteria.state;
  $("job-query").value = criteria.q;
  $("jobs").textContent = "正在查询…";
  $("job-page").textContent = "";
  $("job-prev").disabled = $("job-next").disabled = true;
  const query = new URLSearchParams(criteria);
  if (steps.at(-1)) query.set("after", steps.at(-1));
  const {rows, next} = await api("job-history?" + query);
  if (ticket !== historyVisit || visit !== nonce) return;
  cursors = steps;
  queryState = criteria;
  $("job-page").textContent = `第 ${steps.length} 页 · 本页 ${rows.length} 批`;
  $("job-prev").disabled = steps.length === 1;
  $("job-next").disabled = !next;
  $("job-prev").onclick = guard(() => showHistory(steps.slice(0, -1)));
  $("job-next").onclick = guard(() => showHistory([...steps, next]));
  $("jobs").innerHTML = rows.length ? `<table>
    <thead><tr><th>批次</th><th>创建时间</th><th>进度</th><th>待复核</th><th>失败</th><th>已退回</th><th>已入库</th></tr></thead>
    <tbody>${rows.map((r,i) => `<tr>
      <td><button class="text" data-job="${i}"># ${esc(r.id.slice(0,8))} ↗</button></td>
      <td>${stamp(r.created)}</td><td data-label="进度">${r.total-r.pending} / ${r.total}</td>
      ${[["待复核","review"],["失败","failed"],["已退回","rejected"],["已入库","approved"]].map(([name,k]) =>
        `<td data-label="${name}"><span class="status ${r[k] ? k : ""}">${r[k]}</span></td>`).join("")}
    </tr>`).join("")}</tbody></table>` : "没有匹配的批次。请调整筛选条件或返回第一页。";
  $("jobs").querySelectorAll("button").forEach(b => {
    const row = rows[b.dataset.job];
    b.onclick = guard(() => show("desk", row.id, row.focus));
  });
}
$("job-search").onsubmit = guard((event) => {
  event.preventDefault();
  return showHistory([null], {state: $("job-filter").value, q: $("job-query").value.trim()});
});
$("job-filter").onchange = () => $("job-search").requestSubmit();
$("job-clear").onclick = guard(() => showHistory([null], {state: "all", q: ""}));

async function show(next, id, focus) {
  const n = ++nonce;
  clearTimeout(timer);
  page = next;
  for (const s of document.querySelectorAll("main>section"))
    s.hidden = s.id !== page;
  for (const b of document.querySelectorAll("[data-page]"))
    b.classList.toggle("active", b.dataset.page === page);
  if (page === "bench") return benchmark();
  if (page === "history") return showHistory();
  $("export").disabled = $("summary").disabled = true;
  const target = id || job?.id || (await api("jobs"))[0]?.id;
  if (n !== nonce) return;
  if (!target) {
    $("workspace").innerHTML =
      '<div class="card empty">' +
      icon("杯壶") +
      '<h2>从第一批商品开始</h2><p>用三条虚构资料体验正常入库、售价缺失和多价冲突。</p><button id="demo" class="primary">试用示例批次 →</button></div>';
    $("demo").onclick = () => openForm(true, true);
    return;
  }
  if (focus || job?.id !== target) active = focus || null;
  $("workspace").innerHTML =
    '<div class="grid"><aside class="card queue" id="queue"></aside><article class="card" id="source"></article><article class="card" id="review"></article></div>';
  await refresh(target, n, true);
  if (focus && n === nonce) document.querySelector(".entry.selected")?.scrollIntoView({block:"nearest",inline:"nearest"});
}
async function refresh(target, n, force = false) {
  const data = await api("jobs/" + target);
  if (n !== nonce) return;
  const old = job?.items.find((x) => x.id === active);
  job = data;
  active = active || job.items[0].id;
  $("subtitle").textContent =
    "批次 #" + job.id.slice(0, 8) + "　 /　 " + stamp(job.created);
  $("summary").disabled = false;
  $("export").disabled = !job.items.some((x) => x.record);
  renderList();
  if (force || old?.version !== current().version || old?.following?.status !== current().following?.status) render();
  if (job.finished < job.total)
    timer = setTimeout(
      guard(() => refresh(target, n)),
      800,
    );
}
function current() {
  return job.items.find((x) => x.id === active);
}
// Drafts stay in this tab's memory. Never reuse a draft after a server-side change.
const drafts = new Map();
const draftKey = (row) => row.job + ":" + row.id;
function draftFor(row) {
  const key = draftKey(row);
  const draft = drafts.get(key);
  if (draft && draft.version !== row.version) {
    drafts.delete(key);
    toast("记录已更新，已清除该商品的旧草稿");
    return null;
  }
  return draft?.values;
}
function edits(form) {
  return Object.fromEntries([...new FormData(form)].filter(([, v]) => v.trim()));
}
function changeSummary(changes) {
  return changes.map((d) => d.field + "　" + (d.before ?? "未填写") + " → " +
    (d.after ?? "清空")).join("\n");
}
function nameBoundary(form, split) {
  const panel = $("name-boundary");
  panel.hidden = !split;
  panel.replaceChildren();
  form.confirmedName = null;
  if (!split) return;
  panel.innerHTML = `<b>核对品牌与商品名称</b>
    <p>“${esc(split.原文)}”中没有独立的品牌依据。请向供应商核实，或保留完整名称并清空品牌。</p>
    <label><input type="checkbox" id="name-verified">
      <span>已核实品牌“${esc(split.品牌)}”，商品名称“${esc(split.商品名称)}”</span></label>
    <button type="button" id="name-merge">保留完整名称并清空品牌</button>`;
  $("name-verified").onchange = e => { form.confirmedName = e.target.checked ? split : null; };
  const merge = $("name-merge");
  merge.disabled = split.原文.length > form.elements["商品名称"].maxLength;
  merge.onclick = () => {
    const name = form.elements["商品名称"];
    name.value = split.原文;
    form.elements["品牌"].value = "";
    name.dispatchEvent(new Event("input", {bubbles:true}));
    name.focus();
    toast("已修改草稿，请重新校验");
  };
}
function reviewTools(row, form, original, keys) {
  const note = $("draft-state");
  const preview = $("preview-result");
  const notice = $("review").querySelector(".notice");
  const initialText = notice.textContent;
  const initialClass = notice.className;
  let revision = 0;
  function update() {
    revision++;
    const draft = draftFor(row);
    nameBoundary(form, draft ? null : original?.name_boundary);
    note.hidden = !draft;
    $("discard").hidden = !draft;
    preview.hidden = true;
    notice.className = draft ? "notice neutral" : initialClass;
    notice.textContent = draft ? "已修改字段。点「校验草稿」核对原文与必填项。" : initialText;
    const label = document.querySelector('.entry[data-id="' + row.id + '"] .draft-badge');
    if (label) label.hidden = !draft;
  }
  form.addEventListener("input", () => {
    const values = Object.fromEntries(new FormData(form));
    const changed = keys.some((k) => values[k] !== (original?.evidence[k]?.quote || ""));
    if (changed) drafts.set(draftKey(row), { version: row.version, values });
    else drafts.delete(draftKey(row));
    update();
  });
  $("discard").onclick = () => {
    drafts.delete(draftKey(row));
    renderList();
    render();
  };
  $("preview-item").onclick = guard(async () => {
    const start = ++revision;
    const result = await api("items/" + row.id + "/preview", {
      version: row.version,
      fields: edits(form),
    });
    if (!form.isConnected || start !== revision) return;
    const checked = result.report;
    nameBoundary(form, checked.name_boundary);
    const problems = [...checked.issues];
    if (checked.required_missing.length)
      problems.push("缺少必填项 · " + checked.required_missing.join("、"));
    notice.className = "notice " + (result.approvable ? "ok" : "warn");
    notice.textContent = result.approvable ? "校验通过，请核对后确认入库。" : problems.join(" · ");
    if (result.approvable && checked.name_boundary) {
      notice.textContent = "字段校验通过，入库前请确认品牌与商品名称。";
      notice.className = "notice warn";
    }
    preview.textContent = (changeSummary(result.changes) || "未修改抽取结果") +
      "\n校验保留　" + (Object.entries(checked.values).map(([k,v]) => k + " " + v).join("、") || "无");
    preview.hidden = false;
  });
  update();
}
window.addEventListener("beforeunload", (e) => {
  if (drafts.size) {
    e.preventDefault();
    e.returnValue = true;
  }
});

function renderList() {
  const scroll = $("list")?.scrollTop || 0,
    left = $("list")?.scrollLeft || 0;
  $("queue").innerHTML =
    '<div class="title"><h2>本批商品</h2><span class="count">' +
    job.total +
    ' 件</span></div><div class="row spread muted">抽取进度 <span>' +
    job.finished +
    " / " +
    job.total +
    '</span></div><div class="progress"><div style="width:' +
    (100 * job.finished) / job.total +
    '%"></div></div><div class="list" id="list">' +
    job.items
      .map((r, i) => {
        const title =
          r.record?.values.商品名称 ||
          r.report?.values.商品名称 ||
          r.source.match(/(?:名称|品名):([^;|\n]+)/)?.[1] ||
          r.category + "商品 " + (i + 1);
        return (
          '<button class="entry ' +
          (r.id === active ? "selected" : "") +
          '" data-id="' +
          r.id +
          '">' +
          icon(r.category) +
          "<span><b>" +
          esc(title) +
          "</b><i>" +
          r.category +
          "</i>" +
          status(r.status) +
          '<span class="draft-badge" ' + (draftFor(r) ? "" : "hidden") + '>草稿</span>' +
          "</span></button>"
        );
      })
      .join("") +
    "</div>";
  $("list").scrollTop = scroll;
  $("list").scrollLeft = left;
  $("list")
    .querySelectorAll("button")
    .forEach(
      (b) =>
        (b.onclick = () => {
          active = Number(b.dataset.id);
          renderList();
          render();
        }),
    );
}
function amountPanel(report) {
  if (!report?.amounts?.length) return "";
  const labels = { offer:"候选", excluded:"排除", uncertain:"待核实" };
  return `<details id="amount-check"><summary>核对金额 · ${report.amounts.length} 处</summary>
    <p>点击定位金额和关联条件。候选仍需通过冲突和字段校验，点击不会修改售价。</p>
    ${report.amounts.map((note,i) =>
      `<button type="button" data-amount="${i}" aria-pressed="false">
        <span>${esc(note.label)} · <b>${esc(note.quote)}</b>${esc(note.unit || "")}</span>
        ${note.condition ? `<span>后文 · ${esc(note.condition.quote)}</span>` : ""}
        <small class="${note.kind}">${labels[note.kind]} · ${esc(note.reason)}</small>
      </button>`
    ).join("")}
  </details>`;
}
function amountEvents(r, report) {
  const panel = $("amount-check");
  if (!panel) return;
  panel.ontoggle = () => { if (panel.isConnected && !panel.open) highlight(r); };
  panel.onclick = e => {
    const button = e.target.closest("[data-amount]");
    if (!button) return;
    const note = report.amounts[Number(button.dataset.amount)];
    if (button.getAttribute("aria-pressed") === "true") return highlight(r);
    highlight(r, "价格", note);
    button.setAttribute("aria-pressed", "true");
    $("quote").querySelector("mark")?.scrollIntoView({block:"nearest"});
  };
}

function highlight(r, focus, note = null) {
  $("amount-check")?.querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
  // API offsets count Unicode code points. String.slice uses UTF-16 units.
  const source = Array.from(r.source);
  const report = r.record || r.report;
  const legend = $("source").querySelector(".legend");
  legend.classList.toggle("locating", Boolean(note));
  legend.textContent = note ? note.label + " · " + note.reason + "，点击同一行恢复全部标注。" :
    report?.stock_notes?.length ? "橙色下划线标出待核实的库存说明和相关尺码。请先向供应商确认可售状态，再按单一尺码补交。" :
    report?.conflicts?.尺码 ? "橙色下划线标出待核实尺码。请确认库存，每个尺码单独提交。" :
    report?.conflicts?.功率 || report?.conflicts?.容量 ? "橙色下划线标出有争议的候选值，请向供应商核实唯一规格和售价。" :
    report?.conflicts?.价格?.length ? "绿色为已匹配字段，橙色下划线标出冲突或非固定售价。请退回核实。" :
    "绿色标注为已匹配的原文片段";
  const spans = note ? [["价格", note, note.kind !== "offer"]] : [
    ...(report?.stock_notes || []).map(note => ["尺码", note, true]),
    ...Object.entries(report?.evidence || {}),
    ...Object.entries(report?.conflicts || {}).flatMap(([key, entries]) =>
      entries.map((span) => [key, span, true]),
    ),
  ].sort((a, b) => a[1].start - b[1].start);
  if (note?.condition) spans.push(["价格", note.condition, true]);
  let last = 0,
    html = "";
  for (const [k, v, conflict] of spans) {
    if (v.start < last || (focus && k !== focus)) continue;
    html +=
      esc(source.slice(last, v.start).join("")) +
      '<mark class="' +
      (conflict ? "conflict" : focus ? "on" : "") +
      '">' +
      esc(v.quote) +
      "</mark>";
    last = v.end;
  }
  $("quote").innerHTML = html + esc(source.slice(last).join(""));
}
// Keep numeric edits legible and never slice a surrogate pair.
function amendment(before, after) {
  const a = Array.from(before), b = Array.from(after);
  let left = 0, right = 0;
  while (left < a.length && a[left] === b[left]) left++;
  while (right < Math.min(a.length, b.length) - left &&
      a[a.length - 1 - right] === b[b.length - 1 - right]) right++;
  const digit = c => /[0-9０-９]/.test(c || "");
  while (left && digit(a[left - 1]) && (digit(a[left]) || digit(b[left]))) left--;
  while (right && digit(a[a.length - right]) &&
      (digit(a[a.length - right - 1]) || digit(b[b.length - right - 1]))) right--;
  const line = (chars, title, tag) => {
    const end = chars.length - right;
    const delta = chars.slice(left, end).join("");
    return `<div><small>${title}</small><p>${esc(chars.slice(0,left).join(""))}${delta ?
      "<" + tag + ">" + esc(delta) + "</" + tag + ">" : ""}${esc(chars.slice(end).join(""))}</p></div>`;
  };
  return line(a,"退回前","del") + line(b,"补交后","ins");
}
function lineage(r) {
  const a = r.previous, b = r.following;
  if (!a && !b && r.status !== "rejected") return "";
  return `<section class="revision">
    ${a ? `<div class="row spread"><b>供应商补交</b><button id="previous-job">返回原批次</button></div>
      <p>上次退回 · ${esc(a.reason)}</p>
      <details><summary>对照补交前后原文</summary>${amendment(a.text,r.text)}</details>` : ""}
    ${b ? `<div class="row spread"><b>已补交 · ${states[b.status]}</b><button id="next-job">查看补交批次</button></div>` :
      r.status === "rejected" ? '<button id="correct-source" class="primary">补交供应商资料</button><small>保留本条退回记录，另建关联批次。</small>' : ""}
  </section>`;
}
function bindLineage(r) {
  if (r.previous) $("previous-job").onclick = guard(() => show("desk", r.previous.job, r.previous.id));
  if (r.following) $("next-job").onclick = guard(() => show("desk", r.following.job, r.following.id));
  if (!$("correct-source")) return;
  $("correct-source").onclick = guard(async () => {
    const visit = nonce, button = $("correct-source");
    const events = await api("items/" + r.id + "/events");
    if (visit !== nonce || !button.isConnected) return;
    const modal = $("correction"), input = $("correct-text"), error = $("correct-error");
    const submit = $("correct-submit");
    $("correct-reason").textContent = "本次退回 · " + (events.find(e => e.kind === "reject")?.detail.note || "请核实资料");
    input.value = r.text;
    error.textContent = "";
    input.oninput = () => { error.textContent = ""; };
    $("correct-form").onsubmit = async e => {
      e.preventDefault();
      if (submit.disabled) return;
      submit.disabled = input.disabled = true;
      modal.oncancel = ev => ev.preventDefault();
      modal.querySelector("[data-close]").disabled = true;
      try {
        const next = await api("items/" + r.id + "/corrections", {text:input.value, version:r.version});
        modal.close();
        if (visit === nonce) await show("desk", next.id);
      } catch (err) {
        if (modal.open) error.textContent = err.message;
        else toast(err.message);
      } finally {
        submit.disabled = input.disabled = false;
        modal.oncancel = null;
        modal.querySelector("[data-close]").disabled = false;
      }
    };
    modal.showModal();
  });
}

function render() {
  const r = current(),
    report = r.record || r.report,
    editable = ["review", "failed"].includes(r.status);
  $("source").innerHTML =
    '<div class="title"><h2>供应商原文</h2><span class="count">' +
    r.category +
    '</span></div><div class="source" id="quote"></div><div class="legend">绿色标注为已匹配的原文片段</div><div class="row spread muted"><span>' +
    esc(names[r.model] || "等待执行") +
    "</span><span>" +
    (r.ms == null ? "" : r.ms + " ms") +
    "</span></div>" + lineage(r) + amountPanel(report) +
    "<details><summary>查看原始输入</summary><pre>" +
    esc(r.text) +
    "</pre></details><details><summary>抽取原始输出</summary><pre>" +
    esc(r.raw || "暂无输出") +
    '</pre></details><details id="audit"><summary>处理记录</summary><pre id="events"></pre></details>';
  highlight(r);
  amountEvents(r, report);
  bindLineage(r);
  $("audit").ontoggle = guard(async (e) => {
    if (!e.target.open) return;
    const rows = await api("items/" + r.id + "/events");
    if (active === r.id)
      $("events").textContent = rows
        .map(
          (a) =>
            stamp(a.at) +
            "  " +
            {
              review: "待复核",
              failed: "失败",
              approve: "通过",
              reject: "退回",
              retry: "重试",
              interrupted: "中断",
              corrected: "补交至批次 #" + (a.detail.job || "").slice(0, 8),
              resubmitted: "来自退回批次 #" + (a.detail.job || "").slice(0, 8),
            }[a.kind] +
            " " +
            (a.detail.engine === "hybrid" ? "分流至" + names[a.detail.model] + "　" : "") +
            (a.detail.note || a.detail.error || aliasNote(a.detail.aliases)) +
            (a.detail.confirmed_name ? "\n已确认品牌与名称　" + a.detail.confirmed_name.品牌 + " / " + a.detail.confirmed_name.商品名称 : "") +
            (a.detail.changes?.length ? "\n" + changeSummary(a.detail.changes) : ""),
        )
        .join("\n");
  });
  const head =
    '<div class="title"><h2>结构化字段</h2>' + status(r.status) + "</div>";
  if (!report && !r.error) {
    $("review").innerHTML =
      head + "<p>正在处理商品资料，完成后将自动显示结果。</p>";
    return;
  }
  const required = cfg.required[r.category],
    issues = [...(report?.issues || [])];
  if (report?.required_missing.length)
    issues.push("缺少必填项 · " + report.required_missing.join("、"));
  if (r.error) issues.push(r.error + "。可从原文手动录入。");
  const keys = Object.keys(cfg.schemas[r.category].properties);
  const draft = draftFor(r);
  const fields = keys
    .map((k) => {
      const raw = report?.evidence[k]?.quote || "",
        v = draft?.[k] ?? raw,
        standard = v === raw ? report?.values[k] : null,
        must = required.includes(k);
      return (
        "<label>" +
        k +
        (must ? " <em>*</em>" : "") +
        (standard && standard !== v
          ? "<small>→ " + esc(standard) + "</small>"
          : "") +
        '<input maxlength="180" aria-label="' +
        k +
        '" name="' +
        k +
        '" class="' +
        (must && !v ? "missing" : "") +
        '" value="' +
        esc(v) +
        '" placeholder="' +
        (must ? "请摘录原文" : "未提供") +
        '" ' +
        (editable ? "" : "readonly") +
        "></label>"
      );
    })
    .join("");
  $("review").innerHTML =
    head +
    '<div class="notice ' +
    (issues.length ? "warn" : "ok") +
    '">' +
    (issues.length
      ? esc(issues.join(" · "))
      : "✓　必填项齐全，已匹配 " +
        Object.keys(report.values).length +
        " 个字段") +
    "</div>" +
    (report?.aliases && editable ? '<p class="notice neutral">' + esc(aliasNote(report.aliases)) + "</p>" : "") +
    (editable ? '<div class="row review-tools"><button id="preview-item">校验草稿</button>' +
      '<button id="discard" class="text" hidden>恢复抽取值</button>' +
      '<small id="draft-state" hidden>仅此页面暂存，刷新后丢失</small></div>' +
      '<section id="name-boundary" hidden></section>' +
      '<pre id="preview-result" aria-live="polite" hidden></pre>' : "") +
    '<form id="check"><div class="fields">' +
    fields +
    "</div>" +
    (editable
      ? '<div class="row actions"><p>* 必填，按原文填写</p>' +
        (r.status === "failed" && r.attempts < 3
          ? '<button type="button" id="retry">重试</button>'
          : "") +
        '<button type="button" id="reject">退回</button><button class="primary">确认入库 ✓</button></div>'
      : '<div class="actions row"><button type="button" id="copy">编辑资料并新建任务</button></div>') +
    "</form>";
  const form = $("check");
  for (const el of form.querySelectorAll("input")) {
    el.onfocus = () => highlight(r, el.name);
    el.onblur = () => highlight(r);
    el.oninput = () => {
      el.closest("label").querySelector("small")?.remove();
      el.classList.toggle(
        "missing",
        required.includes(el.name) && !el.value.trim(),
      );
    };
  }
  if (editable) reviewTools(r, form, report, keys);
  const decide = async (action, note = "") => {
    if (form.dataset.busy) return;
    const fields = action === "approve" ? edits(form) : {};
    if (action === "approve" && !$("name-boundary").hidden && !form.confirmedName) {
      $("name-verified").focus();
      toast("请核实品牌与商品名称，或保留完整名称");
      return;
    }
    const visit = nonce;
    form.dataset.busy = "1";
    const controls = form.closest("#review").querySelectorAll("input,button");
    for (const el of controls) el.disabled = true;
    let data;
    try {
      data = await api("items/" + r.id + "/decision", {
        action,
        fields,
        confirmed_name: action === "approve" ? form.confirmedName : null,
        version: r.version,
        note,
      });
    } finally {
      delete form.dataset.busy;
      for (const el of controls) el.disabled = false;
    }
    drafts.delete(draftKey(r));
    if (visit !== nonce) return;
    if (active !== r.id) {
      await refresh(data.id, visit);
      return;
    }
    toast(
      {
        approve: "已入库，可导出本批结果",
        retry: "已加入重试队列",
        reject: "已退回并记录原因",
      }[action],
    );
    await show("desk", data.id);
  };
  form.onsubmit = guard(async (e) => {
    e.preventDefault();
    if (editable) await decide("approve");
  });
  if ($("retry")) $("retry").onclick = guard(() => decide("retry"));
  if ($("reject"))
    $("reject").onclick = guard(async () => {
      const note = prompt("请填写退回原因");
      if (note !== null) await decide("reject", note);
    });
  if ($("copy"))
    $("copy").onclick = () => {
      openForm();
      $("category").value = r.category;
      $("input").value = r.text;
    };
}
const outcomes = { wrong: "错值", missing: "漏填", extra: "多填", correct: "命中" };
function diagnostics(selected, rows, draw) {
  const root = $("diagnostics");
  let sequence = 0;
  const rate = ({ correct, gold, predicted }) =>
    gold + predicted ? (200 * correct / (gold + predicted)).toFixed(2) + "%" : "—";
  root.innerHTML = `<div class="row spread">
    <h2>字段误差分析</h2>
    <div class="row filters">
      <select id="model-filter" aria-label="推理方式">
        ${["adapter", "base", "rules"].map(k => `<option value="${k}">${names[k]}</option>`).join("")}
      </select>
      <select id="stage-filter" aria-label="校验阶段">
        <option value="raw">校验前</option><option value="validated">当前规则校验后</option>
      </select>
    </div></div>
    <p class="muted">回放归档输出，按原文逐字计分。错值同时影响精确率和召回率。点击字段可查看出错样本。</p>
    <div id="breakdown" aria-live="polite"></div>`;
  const target = $("breakdown");
  const model = $("model-filter"), stage = $("stage-filter");
  const update = guard(async () => {
    const request = ++sequence;
    target.textContent = "正在核对归档…";
    const url = `diagnostics?split=${selected}&model=${model.value}&stage=${stage.value}`;
    const data = await api(url);
    if (request !== sequence || !root.isConnected || selected !== split) return;
    const count = data.total;
    const errors = (f) => f.wrong + f.missing + f.extra;
    const fields = data.fields.sort((a, b) => errors(b) - errors(a));
    target.innerHTML = `<div class="counts">
      ${[["微平均 F1", rate(count)], ["命中 / 标注", count.correct + " / " + count.gold],
        ["预测", count.predicted], ["错值", count.wrong], ["漏填", count.missing],
        ["多填", count.extra]].map(([k,v]) => `<div>${k}<b>${v}</b></div>`).join("")}
      </div>
      <div class="diagnosis-grid"><div class="field-errors scroll">
      <table><thead><tr><th>字段</th><th>错值</th><th>漏填</th><th>多填</th><th>F1</th></tr></thead>
      <tbody>${fields.map((f,i) => `<tr><td><button class="text" data-field="${i}">${esc(f.field)}</button></td>
        <td>${f.wrong}</td><td>${f.missing}</td><td>${f.extra}</td><td>${rate(f)}</td></tr>`).join("")}</tbody>
      </table></div><div id="mistakes"></div></div>
      <a class="text" href="/api/${url}" download="errors-${selected}-${model.value}-${stage.value}.json">下载本次分析 JSON ↓</a>`;
    const list = target.querySelector("#mistakes");
    const buttons = target.querySelectorAll("[data-field]");
    const display = (v) => esc(typeof v === "string" ? v : JSON.stringify(v));
    function choose(index) {
      const field = fields[index];
      for (const b of buttons) b.setAttribute("aria-pressed", String(+b.dataset.field === index));
      list.innerHTML = `<b>${esc(field.field)} · ${errors(field)} 条误差</b>` +
        (data.samples.map((sample) => {
          const d = sample.details.find(d => d.field === field.field);
          if (!d || d.result === "correct") return "";
          return `<article><button class="text" data-sample="${esc(sample.id)}">${esc(sample.id)} ↗</button>
            <span>${outcomes[d.result]}</span><div>标注　${d.result === "extra" ? "无" : display(d.expected)}</div>
            <div>预测　${d.result === "missing" ? "未提取" : display(d.actual)}</div>
            <small>${esc(sample.issues.join(" · "))}</small></article>`;
        }).join("") || "<p>当前阶段该字段没有误差。</p>");
    }
    for (const button of buttons) button.onclick = () => choose(+button.dataset.field);
    list.onclick = (e) => {
      const id = e.target.dataset.sample;
      if (!id) return;
      const i = rows.findIndex(r => r.id === id);
      if (i < 0) return;
      $("cases").value = i;
      draw();
      $("cases").focus({ preventScroll: true });
      $("cases").scrollIntoView({ block: "start" });
    };
    if (fields.length) choose(0);
  });
  model.onchange = stage.onchange = update;
  return update();
}

function aliasNote(aliases) {
  return aliases ? "原文别名已匹配，请复核　" +
    Object.entries(aliases).map(([k, v]) => k + " → " + v).join("、") : "";
}

function pricePairs(data) {
  const root = $("metrics");
  root.innerHTML = `
    <section class="card paired">
      <div class="row spread"><h2>只改售价，其他字段会跟着变吗？</h2>
        <select id="pair-stage" aria-label="售价校验阶段"><option value="raw">原始输出</option><option value="validated">严格校验后</option><option value="review">复核候选 · 识别别名</option></select></div>
      <p class="muted">每组只改末尾的价格信息。两条都逐字命中标注才算通过，遇到定金、外币或冲突售价应省略价格。解析失败不算通过。</p>
      <div class="scroll"><table><thead><tr><th>推理方式</th><th>售价通过 / 全部</th><th>其他字段改变 / 可比较</th><th>不可比较</th></tr></thead><tbody id="pair-stats"></tbody></table></div>
      <div class="row spread">
      <select aria-label="选择售价对照组" id="pair-choice">${data.rules.raw.pairs.map((p,i) =>
        `<option value="${i}">${esc(p.id)} · ${esc(p.name)}${p.sides[1].expected === null ? " · 应省略" : " · 改价"}</option>`).join("")}</select>
      <a href="/api/price-pairs" download="price-pairs.json">下载对照 JSON ↓</a></div>
      <div id="pair-text"></div>
      <div class="compare" id="pair-details" aria-live="polite"></div>
    </section>`;
  const stage = $("pair-stage"), choice = $("pair-choice");
  function draw() {
    const outputs = Object.entries(data).map(([kind, d]) => [kind, d[stage.value]]);
    $("pair-stats").innerHTML = outputs.map(([kind, d]) => `<tr><td>${names[kind]}</td>
      <td><b>${d.correct} / ${d.total}</b></td><td>${d.drift} / ${d.comparable}</td><td>${d.invalid} 组</td></tr>`).join("");
    const {sides} = outputs[0][1].pairs[choice.value];
    const pos = (i) => i ? "变更后" : "原资料";
    $("pair-text").innerHTML = sides.map((s,i) =>
      `<div><b>${pos(i)}　·　标注 ${esc(s.expected ?? "省略")}</b><pre>${esc(s.text)}</pre></div>`).join("");
    $("pair-details").innerHTML = outputs.map(([kind,d]) => {
      const p = d.pairs[choice.value];
      const changes = p.drift === null ? "无法比较其他字段" : p.drift.length ?
        "其他字段改变　" + p.drift.map(esc).join("、") : "其他字段未变";
      return `<article><h3>${names[kind]}</h3>${p.sides.map((s,i) =>
        `<p class="${s.correct ? "ok" : "warn"}">${pos(i)}　${esc(s.valid ? (s.actual ?? "省略") : "无效输出")}　${s.correct ? "✓" : "✕"}</p>`).join("")}
        <small>${changes}</small><details><summary>查看两次输出</summary>${p.sides.map((s,i) =>
          `<b>${pos(i)}</b><pre>${esc(stage.value === "raw" ? s.raw : JSON.stringify(s.fields,null,2))}</pre>`).join("")}</details></article>`;
    }).join("");
  }
  stage.onchange = choice.onchange = draw;
  draw();
}

function productForms(data) {
  const labels = {standard:"标准标签", alias:"别名标签", copy:"手写文案"};
  const kinds = Object.keys(labels);
  const pct = (x) => (x * 100).toFixed(2) + "%";
  const rows = Object.entries(data).map(([model, r]) =>
    `<tr><td>${names[model]}</td><td><b>${pct(r.total.f1)}</b></td>
     ${kinds.map(k => `<td>${pct(r.by_form[k].f1)}</td>`).join("")}
     <td>${r.stable} / ${r.fields}</td><td>${r.exact} / ${r.products.length}</td></tr>`).join("");
  $("metrics").innerHTML = `
    <section class="card paired">
      <div class="row spread">
        <h2>同一件商品，换个写法还能抽对吗？</h2>
        <a href="/api/forms" download="forms.json">下载对照 JSON ↓</a>
      </div>
      <p>12 件虚构商品，每件 3 种写法，标注不变。各列按原始输出计算字段级 F1。稳定命中指同一字段在三种写法下都抽对。分流方案依据本组结果设计，属于同组复测。</p>
      <div class="scroll"><table><thead><tr><th>推理方式</th><th>整体</th>
        ${kinds.map(k => `<th>${labels[k]}</th>`).join("")}<th>稳定命中字段</th><th>整件全对</th>
      </tr></thead><tbody id="form-stats">${rows}</tbody></table></div>
      <div class="row spread">
        <select id="form-choice" aria-label="选择改写商品">
          ${data.rules.products.map((p,i) => `<option value="${i}">${esc(p.id)} · ${esc(p.cases.standard.gold["商品名称"])}</option>`).join("")}
        </select>
        <select id="form-model" aria-label="选择改写模型">
          ${Object.keys(data).map(k => `<option value="${k}">${names[k]}</option>`).join("")}
        </select>
      </div>
      <div id="form-stable" class="notice"></div>
      <div id="form-details"></div>
    </section>`;
  const model = $("form-model"), choice = $("form-choice");
  model.value = "adapter";
  function draw() {
    const product = data[model.value].products[choice.value];
    $("form-stable").textContent = "三种写法均命中　" + (product.stable.join("、") || "无");
    const description = {missing:"漏填", extra:"多填", wrong:"错值"};
    $("form-details").innerHTML = kinds.map(k => {
      const row = product.cases[k];
      const errors = row.details.filter(d => d.result !== "correct");
      return `<article><h3>${labels[k]}</h3>${row.route ? "<small>分流至" + names[row.route] + "</small>" : ""}<p>${esc(row.text)}</p>
        <b>${row.exact ? "全部命中" : esc(row.issues.join("、")) || "字段差异"}</b>
        ${errors.map(d => `<p>${description[d.result]} · ${esc(d.field)}　${esc(d.expected ?? "∅")} → ${d.result === "missing" ? "∅" : esc(JSON.stringify(d.actual))}</p>`).join("")}
        <details><summary>标注与原始输出</summary><pre>${esc(JSON.stringify(row.gold,null,2))}</pre><pre>${esc(row.raw)}</pre></details>
      </article>`;
    }).join("");
  }
  model.onchange = choice.onchange = draw;
  draw();
}

function wordingComparison(data) {
  const labels = { rules:"原标签规则", current:"现标签规则", base:"Qwen 基座", mps:"初版 LoRA", original:"原措辞组", varied:"改写组", hybrid:"规则 + 改写组" };
  const groups = { all:"全部", alias:"别名标签", prose:"自然文案", omit:"应省略售价" };
  const moves = {up:"提高", same:"持平", down:"下降"};
  const pct = m => (200 * m.correct / (m.predicted + m.gold)).toFixed(2) + "%";
  const rows = Object.entries(labels).map(([k,label]) => {
    const group = data.tables[k], total = group.all;
    return `<tr class="${["original","varied"].includes(k) ? "trained" : ""}">
      <td>${label}</td><td data-label="全部"><b>${pct(total)}</b></td>
      <td data-label="别名标签">${pct(group.alias)}</td><td data-label="自然文案">${pct(group.prose)}</td>
      <td data-label="应省略售价">${pct(group.omit)}</td><td data-label="合规且未填价">${total.omitted} / ${group.omit.n}</td>
      <td data-label="命中 / 预测 / 标注">${total.correct} / ${total.predicted} / ${total.gold}</td></tr>`;
  }).join("");
  $("metrics").innerHTML = `<section class="card paired wording">
    <div class="row spread"><h2>改写训练文本后，新商品抽得更准吗？</h2>
      <a href="/api/wording?checkpoint=${data.checkpoint}" download="wording-${data.checkpoint}.json">下载逐条结果 JSON ↓</a></div>
    <div class="row">
      <label for="wording-point">检查点</label>
      <select id="wording-point">
        <option value="best">分别按验证损失选优</option>
        <option value="96">同时取第 96 步</option>
        <option value="192">同时取第 192 步</option>
      </select>
      <strong id="wording-steps">原措辞组 ${data.steps.original} 步 → 改写组 ${data.steps.varied} 步</strong>
    </div>
    <p>两组从同一基座各训练 192 步，目标字段不变。固定步数为后续复跑对照。30 个新细分类目各 1 条虚构资料。表中百分比为业务校验前的字段级 Micro-F1。现标签规则已针对本组斜杠分隔样本修正，原规则与模型均保留归档结果。</p>
    <div class="scroll"><table><thead><tr><th>方案</th><th>全部</th><th>别名标签</th><th>自然文案</th><th>应省略售价</th><th>合规且未填价</th><th>命中 / 预测 / 标注</th></tr></thead><tbody id="wording-stats">${rows}</tbody></table></div>
    <p id="route-count">混合回放 · 规则直出 ${data.routing.rules} 条，使用改写组 LoRA ${data.routing.adapter} 条。按当前分流逻辑选择已有输出，未在线推理。</p>
    <p>原措辞组 → 改写组　·　按单条 F1 比较，持平也可能抽错。省略售价要求输出符合字段规范且没有价格键。</p>
    <div id="wording-moves" class="row">
      <button data-move="all" aria-pressed="true">全部 ${data.samples.length}</button>
      ${Object.entries(moves).map(([k,name]) => `<button data-move="${k}" aria-pressed="false">${name} ${data.movements[k]}</button>`).join("")}
    </div>
    <div class="row">
      <select aria-label="测试分组" id="wording-group">${Object.entries(groups).map(([k,v])=>`<option value="${k}">${v}</option>`).join("")}</select>
      <select aria-label="混合方案分流" id="wording-route">
        <option value="all">全部分流</option><option value="rules">规则直出</option><option value="adapter">调用 LoRA</option>
      </select>
      <select aria-label="测试商品" id="wording-case"></select>
    </div>
    <div id="wording-example" aria-live="polite"></div>
  </section>`;
  let movement = "all";
  const point = $("wording-point");
  point.value = data.checkpoint;
  point.onchange = guard(async () => {
    point.disabled = true;
    try {
      await benchmark(point.value);
    } finally {
      point.value = data.checkpoint;
      point.disabled = false;
    }
  });
  const group = $("wording-group"), item = $("wording-case"), route = $("wording-route");
  function draw() {
    const current = data.samples.find(s => s.id === item.value);
    if (!current) {
      $("wording-example").innerHTML = "<p>这一组没有符合条件的样本。</p>";
      return;
    }
    const errorLabel = {missing:"漏填", extra:"多填", wrong:"错值"};
    const detail = (key) => {
      const output = current.outputs[key];
      const errors = output.errors.map(e => {
        const from = e.result === "extra" ? "∅" : esc(e.expected);
        const to = e.result === "missing" ? "∅" : esc(JSON.stringify(e.actual));
        return `<li>${errorLabel[e.result]} · ${esc(e.field)}　${from} → ${to}</li>`;
      }).join("");
      return `<article><strong>${labels[key]} · ${pct(output.metrics)}</strong>
        ${output.issues.length ? `<p>${esc(output.issues.join("、"))}</p>` : ""}
        ${errors ? `<ul>${errors}</ul>` : "<p>字段全部命中</p>"}
        <details><summary>原始输出</summary><pre>${esc(output.raw)}</pre></details></article>`;
    };
    $("wording-example").innerHTML = `<div class="wording-source"><b>${esc(current.id)} · ${groups[current.group]} · ${moves[current.movement]}</b>
      <p>${esc(current.text)}</p><details><summary>查看标注</summary><pre>${esc(JSON.stringify(current.gold,null,2))}</pre></details></div>
      <div class="wording-pair">${detail("original")}${detail("varied")}</div>
      <section class="wording-route-note"><b>混合方案 · ${current.route === "rules" ? "规则直出" : "调用 LoRA"}</b>
        <p>${esc(current.reason)}</p>${detail("hybrid")}</section>
      <details><summary>对照两版标签规则、基座和初版 LoRA</summary>${detail("rules")}${detail("current")}${detail("base")}${detail("mps")}</details>`;
  }
  function filter() {
    const subset=data.samples.filter(s => (group.value==="all" || s.group===group.value) && (movement==="all" || s.movement===movement) && (route.value==="all" || s.route===route.value));
    item.innerHTML = subset.map(s => `<option value="${esc(s.id)}">${esc(s.id)} · ${esc(s.gold["商品名称"])}</option>`).join("");
    item.disabled = !subset.length;
    draw();
  }
  $("wording-moves").onclick = e => {
    const change = e.target.dataset.move;
    if (!change) return;
    movement=change;
    for (const button of $("wording-moves").children)
      button.setAttribute("aria-pressed", String(button.dataset.move===movement));
    filter();
  };
  group.onchange = filter;
  route.onchange = filter;
  item.onchange = draw;
  filter();
}

function targetOrderPanel(data) {
  const titles = {unseen:"措辞实验", test:"模板留出", challenge:"手写压力", forms:"同品改写"};
  const moves = {up:"提高", same:"持平", down:"下降"};
  const score = m => 200*m.correct/(m.predicted+m.gold);
  const pct = m => score(m).toFixed(2) + "%";
  const card = ([key, g]) => {
    const delta = (score(g.after)-score(g.before)).toFixed(2);
    return `<button data-split="${key}" aria-pressed="${key === "unseen"}">
      <small>${titles[key]} · ${g.size} 条</small>
      <b>${pct(g.before)} → ${pct(g.after)}</b>
      <span>${delta > 0 ? "+" : ""}${delta} 个百分点</span></button>`;
  };
  $("metrics").innerHTML = `<section class="card paired wording" id="order-trial">
    <div class="row spread"><h2>顺着原文输出字段，漏填会变少吗？</h2>
      <a href="/api/target-order" download="target-order.json">下载全部逐条对照 ↓</a></div>
    <p>两组使用同一批 192 条虚构训练资料。只改变目标 JSON 的键顺序，从固定顺序改为字段值在原文中的出现顺序。两组均取第 ${data.step} 步，单次训练 LoRA 可训练参数 ${data.trainable.toLocaleString("en-US")} 个。</p>
    <div id="order-groups">${Object.entries(data.groups).map(card).join("")}</div>
    <small>选择数据集查看详情。原始字段 Micro-F1 按键和值计分，忽略 JSON 键顺序。各组单独计算，均为已有开发样本。</small>
    <div id="order-stats"></div>
    <div class="row">
      <label for="order-move">单条 F1</label><select id="order-move"></select>
      <label for="order-case">测试商品</label><select id="order-case"></select>
    </div>
    <div id="order-example" aria-live="polite"></div>
    <p>无法解析的输出计为零个预测，保留所有漏填。整条命中需要所有字段和值一致。单条持平仍可能有不同的错误。</p>
  </section>`;
  let group;
  const picker = $("order-case"), movement = $("order-move");
  const sides = {before:"固定顺序",after:"原文顺序"};
  const outcome = {missing:"漏填",extra:"多填",wrong:"错值"};
  function draw() {
    const row = group.samples.find(s => s.id === picker.value);
    if (!row) {
      $("order-example").textContent = "该组没有符合条件的商品。";
      return;
    }
    const article = ([key,title]) => {
      const s = row[key], score = pct({...s, gold:Object.keys(row.gold).length});
      const errors = s.errors.map(e => `<li>${outcome[e.result]} · ${esc(e.field)}　${esc(e.expected ?? "∅")} → ${esc(e.actual === null ? "∅" : JSON.stringify(e.actual))}</li>`).join("");
      return `<article><b>${title} · ${score}</b>
          ${s.issues.length ? "<p>无法解析为有效对象</p>" : ""}
          ${s.exact ? "<p>整条命中</p>" : "<ul>"+errors+"</ul>"}
          <details><summary>原始输出</summary><pre>${esc(s.raw)}</pre></details></article>`;
    };
    $("order-example").innerHTML = `<div class="wording-source">
      <b>${esc(row.id)} · ${esc(row.category)} · ${moves[row.movement]}</b>
      <p>${esc(row.text)}</p><details><summary>查看标注</summary><pre>${esc(JSON.stringify(row.gold,null,2))}</pre></details>
      </div><div class="wording-pair">${Object.entries(sides).map(article).join("")}</div>`;
  }
  function filter() {
    const subset = group.samples.filter(s => movement.value==="all" || s.movement===movement.value);
    picker.innerHTML = subset.map(s => `<option value="${esc(s.id)}">${esc(s.id)} · ${esc(s.gold["商品名称"])}</option>`).join("");
    picker.disabled = !subset.length;
    draw();
  }
  function choose(key) {
    group = data.groups[key];
    for (const b of $("order-groups").children) b.setAttribute("aria-pressed",String(b.dataset.split === key));
    const columns = {exact:"整条命中",missing:"漏填",extra:"多填",wrong:"错值",invalid:"无法解析"};
    $("order-stats").innerHTML = `<div class="scroll"><table>
      <thead><tr><th>目标顺序</th><th>字段 F1</th>${Object.values(columns).map(k=>"<th>"+k+"</th>").join("")}</tr></thead>
      <tbody>${Object.entries(sides).map(([k,v])=>`<tr><td>${v}</td><td>${pct(group[k])}</td>${Object.entries(columns).map(([id,label])=>
        `<td data-label="${label}">${group[k][id]}${id==="exact" ? " / "+group.size : ""}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
    movement.innerHTML = `<option value="all">全部 ${group.size}</option>` +
      Object.entries(moves).map(([k,v])=>`<option value="${k}">${v} ${group.movements[k]}</option>`).join("");
    filter();
  }
  $("order-groups").onclick = e => {
    const button = e.target.closest("button");
    if (button) choose(button.dataset.split);
  };
  movement.onchange = filter;
  picker.onchange = draw;
  choose("unseen");
}

function distractionPanel(data) {
  const labels = {rules:"标签规则", original:"原措辞组", varied:"改写组", hybrid:"规则 + 改写组"};
  const cell = (title, value) => `<td data-label="${title}">${value}</td>`;
  const rows = Object.entries(labels).map(([key,label]) => {
    const m = data[key];
    return `<tr><td>${label}</td>${cell("原始售价", m.all.raw_ok + " / 12")}
      ${cell("有价组", m.priced.raw_ok + " / 6")}${cell("无价组", m.omitted.raw_ok + " / 6")}
      ${cell("复核候选", m.all.review_ok + " / 12")}${cell("整条完全正确", m.all.exact + " / 12")}
      ${cell("原始字段 F1", (m.metrics.f1 * 100).toFixed(2) + "%")}</tr>`;
  }).join("");
  const options = data.varied.pairs.map(p => `<option value="${p.id}">${p.id} · ${esc(p.gold["商品名称"])}</option>`).join("");
  $("metrics").innerHTML = `<section class="card paired wording" id="distractor">
    <div class="row spread"><h2>多一笔无关金额，售价会跟着变吗？</h2>
      <a href="/api/distractions" download="distractions.json">下载逐条结果 JSON ↓</a></div>
    <p>同一件虚构商品，只多写一笔原价、运费等金额。每组两次都答对才得分。售价按原文核对，未给售价时应省略。字段名不合规或解析失败均不算正确。</p>
    <div class="scroll"><table><thead><tr><th>方案</th><th>原始售价</th><th>有价组</th><th>无价组</th>
      <th>复核候选售价</th><th>整条完全正确</th><th>原始字段 F1</th></tr></thead><tbody>${rows}</tbody></table></div>
    <p>混合方案有 ${data.hybrid.rules} / 24 条走规则，其余调用改写组 LoRA。整条完全正确要求原始输出的所有字段和值都与标注一致。复核候选仍需人工确认。</p>
    <div class="row"><label for="interference-model">方案</label>
      <select id="interference-model">${Object.entries(labels).map(([k,v])=>`<option value="${k}">${v}</option>`).join("")}</select>
      <label for="interference-id">对照商品</label><select id="interference-id">${options}</select></div>
    <div id="interference-detail" aria-live="polite"></div>
  </section>`;
  const model = $("interference-model"), picker = $("interference-id");
  const price = obj => obj === null ? "未通过字段校验" : esc(obj["价格"] ?? "未填写");
  function render() {
    const p = data[model.value].pairs.find(x => x.id === picker.value);
    $("interference-detail").innerHTML = `<div class="wording-source"><b>目标售价 · ${esc(p.gold["价格"] ?? "应省略")}</b>
      <p>${esc(p.text)}<mark>；${esc(p.extra)}</mark></p>
      <small>黄色部分只出现在第二条资料中。两条的目标字段相同。</small>
      <details><summary>完整标注</summary><pre>${esc(JSON.stringify(p.gold,null,2))}</pre></details></div>
      <div class="wording-pair">${p.sides.map((s,i)=>`<article><b>${i?"追加金额后":"原资料"} · ${s.route ? (s.route === "rules" ? "规则直出":"调用 LoRA") : labels[model.value]}</b>
        <p>原始售价　${price(s.raw)} · ${s.raw_ok ? "正确":"未通过"}</p>
        <p>复核候选　${price(s.review)} · ${s.review_ok ? "正确":"未通过"}</p>
        <details><summary>原始输出</summary><pre>${esc(s.output)}</pre></details></article>`).join("")}</div>`;
  }
  model.value = "varied";
  model.onchange = picker.onchange = render;
  render();
}

function specPanel(data) {
  const names = {rules:"标签规则", varied:"固定顺序 LoRA", mention:"原文顺序 LoRA"};
  const verdict = {correct:"正确", invalid:"契约无效", false_fill:"误填", wrong:"错值", miss:"漏填"};
  const buttons = Object.entries(names).map(([key,label]) => {
    const {raw,review} = data.arms[key].summary;
    return `<button type="button" data-arm="${key}">
      <span>${label}</span><b>${raw.paired} → ${review.paired} <small>/ 12 组</small></b>
      <small>原始误填 ${raw.false_fill} 条 · 无效 ${raw.invalid} 条</small></button>`;
  }).join("");
  $("metrics").innerHTML = `<section id="spec-panel" class="card paired wording">
    <div class="row spread"><h2>没写规格，模型会留空吗？</h2>
      <a href="/api/spec-pairs" download="spec-pairs.json">下载逐组结果 ↓</a></div>
    <p>12 组虚构商品，每组只追加一项规格。缺失时留空、补充后摘对才算通过。对比本机归档的原始输出 → 复核候选。</p>
    <div id="spec-arms" aria-label="选择方案">${buttons}</div>
    <div class="row">
      <label for="spec-filter">筛选</label>
      <select id="spec-filter"><option value="all">全部</option><option value="fixed">复核纠正</option><option value="failed">复核仍未通过</option><option value="invalid">原始契约无效</option></select>
      <label for="spec-id">对照组</label><select id="spec-id"></select>
    </div>
    <div id="spec-result" aria-live="polite"></div>
    <small>只评目标字段。契约无效包括未知字段、重复键、类型或格式错误。复核候选仍需人工确认。</small>
  </section>`;
  let arm = "mention";
  const picker = $("spec-id"), filter = $("spec-filter");
  const outcome = (stage, item) => `<p>${stage}　<strong class="${item.status === "correct" ? "ok" : "bad"}">${verdict[item.status]}</strong>
    ${item.status === "invalid" ? "" : esc(item.value ?? "未填写")}</p>`;
  function render() {
    const g = data.groups.find(x => x.id === picker.value);
    if (!g) {
      $("spec-result").innerHTML = "<p>当前方案下没有符合筛选条件的组。</p>";
      return;
    }
    const details = data.arms[arm].details;
    $("spec-result").innerHTML = `<div class="wording-source"><b>${esc(g.id)} · 核对${esc(g.field)}</b>
      <p>${esc(g.text)}<mark>${esc(g.addition)}</mark></p>
      <small>高亮内容仅出现在补充后的资料里</small></div>
      <div class="wording-pair">${["absent","present"].map((side,i) => {
        const item = details[g.id + "-" + side];
        return `<article><b>${i ? "补充后 · 应摘录 " + esc(g.target) : "补充前 · 应留空"}</b>
          ${outcome("原始输出",item.raw)}${outcome("复核候选",item.review)}
          ${item.problems.length ? `<p class="bad">原始契约 · ${esc(item.problems.join("、"))}</p>` : ""}
          <details><summary>查看模型或规则原文</summary><pre>${esc(item.output)}</pre></details></article>`;
      }).join("")}</div>`;
  }
  function refresh() {
    for (const btn of $("spec-arms").children)
      btn.setAttribute("aria-pressed", String(btn.dataset.arm === arm));
    const {raw, review} = data.arms[arm].summary;
    const previous = picker.value || "W02";
    const groups = data.groups.filter(g => {
      if (filter.value === "invalid") return ["absent","present"].some(side =>
        data.arms[arm].details[g.id + "-" + side].raw.status === "invalid");
      const passed = review.pairs.includes(g.id);
      return filter.value === "all" || (filter.value === "fixed" ? passed && !raw.pairs.includes(g.id) : !passed);
    });
    picker.replaceChildren(...groups.map(g => new Option(g.id + " · " + g.field + " · " + g.target, g.id)));
    picker.disabled = !groups.length;
    if (groups.some(g => g.id === previous)) picker.value = previous;
    render();
  }
  for (const btn of $("spec-arms").children)
    btn.onclick = () => { arm = btn.dataset.arm; refresh(); };
  filter.onchange = refresh;
  picker.onchange = render;
  refresh();
}


function quoteOrderPanel(data) {
  const names = {rules:"原标签规则", varied:"固定顺序 LoRA", mention:"原文顺序 LoRA", current:"现行标签规则"};
  const titles = {first:"售价在前",last:"售价在后",conflict:"报价冲突"};
  const verdict = {correct:"正确", invalid:"契约无效", miss:"漏填", wrong:"错值", false_fill:"误填"};
  const ids = data.rows.filter(row => row.id.endsWith("-first")).map(row => row.id.split("-")[0]);
  const html = Object.entries(names).map(([key,name]) => {
    const s = data.arms[key].summary;
    return `<button type="button" data-method="${key}" aria-pressed="${key === "current"}">
      <b>${name}</b><span>三项通过　${s.raw.all_three} → ${s.review.all_three} / 12 组</span>
      <small>可复核入库　${s.valid_ready} / 24 条有效报价</small></button>`;
  }).join("");
  $("metrics").innerHTML = `<section class="card paired wording" id="quote-order-panel">
    <div class="row spread"><h2>换个顺序，售价还能抽对吗？</h2>
    <a href="/api/quote-order" download="quote-order.json">下载全部对照 ↓</a></div>
    <p>同一件商品先交换两笔金额的位置，再改成两笔都有效。前两条须摘对售价，第三条须留空。对比原始输出 → 复核候选。</p>
    <div id="quote-methods">${html}</div>
    <p id="quote-ready"></p>
    <div class="row"><label for="quote-group">查看商品</label>
      <select id="quote-group">${ids.map((id,i) => `<option value="${esc(id)}">${esc(id)} · ${esc(data.rows[i*3].category)}</option>`).join("")}</select>
      <small>切换方案保留当前商品</small></div>
    <div id="quote-cases" aria-live="polite"></div>
    <p>这是 12 件合成商品的开发实验。前三种方案为历史归档，现行规则在观察到作废标签误拦后调整。具备入库条件仍需人工批准。</p>
  </section>`;
  let method = "current";
  $("quote-group").value = "Q04";
  function render() {
    const selected = data.arms[method];
    const summary = selected.summary;
    $("quote-ready").textContent = "两种顺序都抽对售价的原始输出 " + summary.raw.both +
      " / 12 组。冲突时仍具备入库条件的记录 " + summary.conflict_ready + " / 12 条。";
    const id = $("quote-group").value;
    const rows = data.rows.filter(row => row.id.startsWith(id + "-"));
    const common = rows[0].text.split("；").slice(0,-2).join("；");
    $("quote-cases").innerHTML = `<div class="wording-source">${esc(common)}</div>` +
      rows.map(row => {
        const d = selected.details[row.id];
        const side = row.id.split("-")[1];
        const score = (stage,title) => `<span>${title} <b class="${d[stage] === "correct" ? "ok":"bad"}">${verdict[d[stage]]}</b></span>`;
        return `<article><b>${titles[side]} · 应${row.target ? "填 " + esc(row.target) : "留空"}</b>
          <p><mark>${esc(row.text.slice(common.length+1))}</mark></p>
          <div class="row">${score("raw","原始")}${score("review","复核")}<small>${d.ready ? "待人工确认" : "不具备入库条件"}</small></div>
          <details><summary>查看原始输出</summary><pre>${esc(selected.output[row.id])}</pre></details></article>`;
      }).join("");
  }
  $("quote-methods").onclick = event => {
    const button = event.target.closest("button[data-method]");
    if (!button) return;
    method = button.dataset.method;
    for (const b of $("quote-methods").children) b.setAttribute("aria-pressed", String(b === button));
    render();
  };
  $("quote-group").onchange = render;
  render();
}

function priceTermsPanel(data, unit = false) {
  const endpoint = unit ? "unit-prices" : "price-terms";
  const modes = unit
    ? {plain:"普通售价",unit:"明确单件",bulk:"非单件计价",restricted:"有条件或待核实"}
    : {plain:"普通单价", limited:"只有条件价", paired:"两种价格并列", conflict:"普通售价冲突"};
  const verdict = {correct:"价格正确",invalid:"格式无效",miss:"漏填",wrong:"价格错误",false_fill:"误填价格"};
  const products = data.rows.filter(row => row.id.endsWith("-plain"));
  const label = {archive:"原复核",current:"现复核",hybrid:"混合分流"};
  $("metrics").innerHTML = `<section class="card paired wording" id="terms-panel">
    <div class="row spread"><h2>${unit ? "按件标价就能单件下单吗？" : "什么价格能作为单件售价？"}</h2>
      <a href="/api/${endpoint}" download="${endpoint}.json">下载全部对照 ↓</a></div>
    <p>${products.length} 件合成商品，每件 4 种报价。前两列复用同一份原始输出，混合分流按当前规则选路，模型分支使用归档输出。</p>
    <div class="row"><label for="terms-model">原始输出</label>
      <select id="terms-model"><option value="varied">固定顺序 LoRA</option>
      <option value="mention">原文顺序 LoRA</option><option value="rules">历史标签规则</option></select>
      <label for="terms-id">查看商品</label>
      <select id="terms-id">${products.map(row => {
        const id = row.id.split("-")[0];
        return `<option value="${esc(id)}">${esc(id)} · ${esc(row.category)}</option>`;
      }).join("")}</select>
      <button type="button" id="terms-next">下一件 →</button>
      <button type="button" id="terms-risk">下一件原误放行 →</button>
    </div>
    <div id="terms-result" aria-live="polite"></div>
    <p>达到入库条件后仍需人工确认。以上是已知样本的本地回放，未重训模型，也未向店铺写入数据。</p>
  </section>`;
  function render() {
    const arm = data.arms[$("terms-model").value];
    const id = $("terms-id").value;
    const stages = Object.keys(label).filter(k => arm[k]);
    const risk = $("terms-risk");
    const failed = new Set(arm.archive.summary.unsafe.map(key => key.split("-")[0]));
    risk.disabled = !failed.size;
    risk.textContent = failed.size ? "查看原误放行 · " + failed.size + " 件 →" : "原复核无误放行";
    risk.onclick = () => {
      const pick = $("terms-id");
      for (let i = 0; i < products.length; i++) {
        pick.selectedIndex = (pick.selectedIndex + 1) % products.length;
        if (failed.has(pick.value)) break;
      }
      render();
    };
    const rows = data.rows.filter(r => r.id.startsWith(id + "-"));
    const common = rows[0].text.split("；").slice(0,-1).join("；");
    $("terms-result").innerHTML = `<div id="terms-totals">${stages.map(stage => {
      const ready = arm[stage].summary.ready;
      if (unit) {
        const misses = ready.bulk + ready.restricted;
        return `<article><b>${label[stage]}</b>
          <div>明确单件可送审 <strong>${ready.unit} / ${products.length}</strong></div>
          <div>其他计价或限制误放行 <strong class="${misses ? "warn" : ""}">${misses} / ${2 * products.length}</strong></div></article>`;
      }
      return `<article><b>${label[stage]}</b>
        <div>条件价误放行 <strong class="${ready.limited ? "warn" : ""}">${ready.limited} / ${products.length}</strong></div>
        <div>并列时可送审 <strong>${ready.paired} / ${products.length}</strong></div></article>`;
    }).join("")}</div>
    <div class="wording-source"><b>${esc(id)}</b>　${esc(common)}</div>
    <div id="terms-cases">${rows.map(row => {
      const side = row.id.split("-")[1];
      const route = data.routes[row.id];
      const override = data.overrides[row.id];
      const outcome = arm.archive.details[row.id].raw;
      const current = arm.current.details[row.id];
      const notes = [...current.issues];
      if (current.missing.length) notes.push("缺少必填字段 · " + current.missing.join("、"));
      const status = current.ready ? "整条可送审" : notes.join("。");
      const rawLabel = !row.target && outcome === "correct" ? "按要求留空" : verdict[outcome];
      return `<article data-side="${side}">
        <div class="row spread"><b>${modes[side]}</b><small>应${row.target ? "填 " + esc(row.target) : "留空"}</small></div>
        <mark>${esc(row.text.slice(common.length + 1))}</mark>
        <div class="terms-stages">${stages.map(k => {
          const score = arm[k].details[row.id];
          const unsafe = score.ready && score.review !== "correct";
          return `<div><small>${label[k]}</small>
            <b class="${unsafe ? "warn" : score.ready ? "pass" : ""}">${unsafe ? "误放行" : score.ready ? "可送审" : "拦截"}</b></div>`;
        }).join("")}</div>
        <p>现复核 · ${esc(status)}</p>
        <details><summary>原始输出 · ${rawLabel}</summary>
          <pre>${esc(arm.output[row.id])}</pre>
          ${arm.hybrid ? `<p>分流至${route.route === "rules" ? "标签规则" : "LoRA"} · ${esc(route.reason)}</p>
          ${override ? `<pre>${esc(override)}</pre>` : ""}` : ""}
        </details></article>`;
    }).join("")}</div>`;
  }
  $("terms-model").onchange = $("terms-id").onchange = render;
  $("terms-next").onclick = () => {
    const pick = $("terms-id");
    pick.selectedIndex = (pick.selectedIndex + 1) % pick.options.length;
    render();
  };
  render();
}

function packingPanel(data) {
  const names = {varied:"固定顺序 LoRA",varied_hybrid:"固定顺序 + 分流",
    mention:"原文顺序 LoRA",mention_hybrid:"原文顺序 + 分流",rules:"标签规则"};
  const modes = {plain:"无包装信息",delivery:"只加配送优惠",pack:"只加包装",both:"包装与配送同时出现"};
  const products = data.rows.filter(r => r.id.endsWith("-plain"));
  $("metrics").innerHTML = `<section id="packing-panel" class="card paired wording">
    <div class="row spread"><h2>包邮会被填进包装吗？</h2>
      <a href="/api/packing" download="packing.json">下载 48 条对照 ↓</a></div>
    <p>12 件合成商品，每件改写 4 次。标签和自然句各 24 条。整条正确要求所有字段与标注一致，含可选包装。</p>
    <div class="row">
      <label for="packing-arm">方案</label><select id="packing-arm">${Object.entries(names).map(([key,name]) =>
        `<option value="${key}">${name}</option>`).join("")}</select>
      <label for="packing-id">商品</label><select id="packing-id">${products.map(r =>
        `<option value="${esc(r.id.split("-")[0])}">${esc(r.id.split("-")[0])} · ${esc(r.expected.商品名称)}</option>`).join("")}</select>
      <button type="button" id="packing-next">下一组差异 →</button>
    </div>
    <div id="packing-result" aria-live="polite"></div>
    <p>模型输出取自本机归档。分流按当前规则选路，复核通过仍需人工确认。差异按复核后字段与标注比较。</p>
  </section>`;
  function render(next = false) {
    const name = $("packing-arm").value;
    const arm = data.arms[name], totals = arm.summary;
    const picker = $("packing-id");
    const failures = products.map((r,i) => i).filter(i =>
      Object.keys(modes).some(mode => !arm.scores[picker.options[i].value+"-"+mode].ready_exact));
    $("packing-next").disabled = !failures.length;
    if (next && failures.length)
      picker.selectedIndex = failures.find(i => i > picker.selectedIndex) ?? failures[0];
    const rows = data.rows.filter(r => r.id.startsWith(picker.value + "-"));
    const summary = [
      ["原始整条正确",totals.literal,data.rows.length],
      ["正确且可送审",totals.ready_exact,data.rows.length],
      ["可送审但有差异",totals.ready_wrong,totals.ready],
      ["四种写法全通过且正确",totals.complete,products.length]
    ];
    $("packing-result").innerHTML = `<div class="pack-grid pack-summary">${summary.map(([title,n,count]) =>
      `<article>${title}<strong>${count ? n+" / "+count : "暂无送审"}</strong></article>`).join("")}</div>
      <div class="wording-source"><b>${rows[0].style === "prose" ? "自然句" : "标签"}</b>　${esc(rows[0].text)}</div>
      <div class="pack-grid">${rows.map(r => {
        const score = arm.scores[r.id], mode = r.id.split("-")[1];
        const route = data.routes[r.id];
        const verdict = score.ready_exact ? "正确且可送审" : score.ready ? "有差异仍可送审" : "需处理";
        const note = name.endsWith("_hybrid") ? (route.route === "rules" ? "标签规则" : "模型") + " · " + route.reason : "";
        return `<article data-mode="${mode}">
          <div class="row spread"><b>${modes[mode]}</b><strong class="${score.ready_exact ? "pass":"warn"}">${verdict}</strong></div>
          <div class="pack-delta">${esc(r.text.slice(rows[0].text.length+1) || "保持原文")}</div>
          <div>包装标注　${esc(r.expected.包装 || "留空")}　／　复核后　${esc(score.fields === null ? "无效输出" : score.fields.包装 || "留空")}</div>
          <div>${score.fields === null ? "未生成有效字段" : score.exact ? "全部字段一致" : "差异字段　" + esc(score.different.join("、"))}</div>
          <details><summary>查看原始输出与复核依据</summary>
            ${note ? `<p>${esc(note)}</p>` : ""}
            <pre>${esc(score.raw)}</pre>
            <p>标注　${esc(JSON.stringify(r.expected))}</p>
            <p>复核　${esc(score.issues.join("；") || "未触发提示")}</p>
          </details>
        </article>`;
      }).join("")}</div>`;
  }
  $("packing-id").value = "P11";
  $("packing-id").onchange = $("packing-arm").onchange = () => render();
  $("packing-next").onclick = () => render(true);
  render();
}

const splits = ["packing","unit-prices","price-terms","quote-order","spec-pairs","test","challenge","pairs","forms","wording","distractions","target-order"];
let split = "test";
for (const id of splits)
  $(id).onclick = guard(async () => {
    split = id;
    await benchmark();
  });
let benchmarkRequest = 0;
async function benchmark(checkpoint = "best") {
  const request = ++benchmarkRequest;
  const selected = split, visit = nonce;
  const paths = {"unit-prices":"unit-prices",packing:"packing","price-terms":"price-terms","quote-order":"quote-order","spec-pairs":"spec-pairs","target-order":"target-order", distractions:"distractions", forms:"forms", pairs:"price-pairs", wording:"wording?checkpoint=" + checkpoint};
  const data = await api(paths[selected] || "benchmarks?split=" + selected);
  if (request !== benchmarkRequest || split !== selected || visit !== nonce) return;
  for (const id of splits)
    $(id).classList.toggle("active", selected === id);
  if (selected === "packing") return packingPanel(data);
  if (selected === "unit-prices" || selected === "price-terms") return priceTermsPanel(data, selected === "unit-prices");
  if (selected === "quote-order") return quoteOrderPanel(data);
  if (selected === "spec-pairs") return specPanel(data);
  if (selected === "target-order") return targetOrderPanel(data);
  if (selected === "distractions") return distractionPanel(data);
  if (selected === "wording") return wordingComparison(data);
  if (selected === "forms") return productForms(data);
  if (selected === "pairs") return pricePairs(data);
  const rows = data.adapter.rows;
  const pct = (x) => (x * 100).toFixed(2) + "%";
  $("metrics").innerHTML =
    '<div class="card scroll"><table><tr><th>推理方式</th><th>精确率</th><th>召回率</th><th>F1</th><th>JSON 合法率</th><th>多填字段率</th><th>平均延迟</th></tr>' +
    Object.entries(data)
      .map(([k, v]) => {
        const m = v.metrics;
        return (
          "<tr><td>" +
          names[k] +
          "</td>" +
          [
            m.raw.precision,
            m.raw.recall,
            m.raw.f1,
            m.json_rate,
            m.hallucination_rate,
          ]
            .map((x) => "<td>" + pct(x) + "</td>")
            .join("") +
          "<td>" +
          m.mean_ms +
          " ms</td></tr>"
        );
      })
      .join("") +
    '</table></div><section class="card" id="diagnostics"></section><select aria-label="选择测试样本" id="cases">' +
    rows
      .map(
        (r, i) =>
          '<option value="' +
          i +
          '">' +
          r.id +
          " · " +
          esc(r.gold.商品名称) +
          "</option>",
      )
      .join("") +
    '</select><div id="case"></div>';
  function draw() {
    const i = $("cases").value;
    const prediction = (model) => data[model].rows.find(r => r.id === rows[i].id)?.raw ?? "缺少记录";
    $("case").innerHTML =
      '<div class="card"><h3>测试原文</h3><pre>' +
      esc(rows[i].text) +
      '</pre></div><div class="compare">' +
      [
        ["人工设定的合成标签", JSON.stringify(rows[i].gold)],
        ["标签规则", prediction("rules")],
        ["Qwen2.5 基座", prediction("base")],
        ["MPS LoRA", rows[i].raw],
      ]
        .map(([title, s]) => {
          try {
            s = JSON.stringify(JSON.parse(s), null, 2);
          } catch {}
          return (
            '<div class="card"><h2>' +
            title +
            "</h2><pre>" +
            esc(s) +
            "</pre></div>"
          );
        })
        .join("") +
      "</div>";
  }
  $("cases").onchange = draw;
  draw();
  await diagnostics(selected, rows, draw);
}
document
  .querySelectorAll("[data-page]")
  .forEach((b) => (b.onclick = guard(() => show(b.dataset.page))));
guard(async () => {
  cfg = await api("config");
  $("engine").textContent = names[cfg.engine];
  $("category").innerHTML = Object.keys(cfg.schemas)
    .map((k) => "<option>" + k + "</option>")
    .join("");
  await show("desk");
})();
