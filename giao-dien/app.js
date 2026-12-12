"use strict";

const $ = (id) => document.getElementById(id);
const editor = $("log");
const submit = $("run");
const countLabel = $("count");
const formMessage = $("form-message");
const progress = $("progress-message");
const result = $("result");
const state = { current: null, active: null, page: "editor", submitting: false, limit: 6000, timer: null };
let sampleRequest;
const isActive = ({ status }) => status === "extracting" || status === "writing";
const stateLabels = {
  extracting: "Đang trích xuất",
  writing: "Đang biên tập",
  done: "Hoàn tất",
  failed: "Gặp lỗi",
};
function element(tag, text, className) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  if (className) item.className = className;
  return item;
}

async function request(path, options) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.error || "Yêu cầu không thành công.");
    error.status = response.status;
    throw error;
  }
  return data;
}

function loadSample() {
  sampleRequest ??= request("/api/sample").then((sample) => {
    $("model").textContent = `Ollama · ${sample.model}`;
    state.limit = sample.limit;
    updateInput();
    return sample;
  }).catch((error) => {
    sampleRequest = null;
    throw error;
  });
  return sampleRequest;
}

function message(target, text = "", error = false) {
  target.textContent = text;
  target.classList.toggle("error", error);
}

function editorLength() {
  return Array.from(editor.value).length;
}

function setInput(value, notice) {
  editor.value = value;
  const tooLong = updateInput();
  message(formMessage, tooLong ? "Nhật ký quá dài. Hãy rút ngắn trước khi chạy." : notice, tooLong);
}

function updateInput() {
  const count = editorLength();
  const tooLong = count > state.limit;
  countLabel.textContent = `${count.toLocaleString("vi-VN")} / ${state.limit.toLocaleString("vi-VN")} ký tự`;
  countLabel.classList.toggle("error", tooLong);
  submit.disabled = Boolean(state.active || state.submitting || !editor.value.trim() || tooLong);
  return tooLong;
}

function showPage(page) {
  state.page = page;
  for (const name of ["editor", "history"]) {
    $(`${name}-page`).hidden = name !== page;
    const nav = $(`nav-${name}`);
    if (name === page) nav.setAttribute("aria-current", "page");
    else nav.removeAttribute("aria-current");
  }
  if (page === "history") loadHistory();
}

function step(id, text, status) {
  const node = $(id);
  node.className = status || "";
  node.querySelector(".step-status").textContent = text;
}

function showRun(run) {
  result.hidden = run.status !== "done";
  const hasFacts = run.fact_count > 0;
  const firstStatus = hasFacts ? "done" : run.status === "failed" ? "failed" : "active";
  const firstText = hasFacts ? `Đã bàn giao ${run.fact_count} dữ kiện` : stateLabels[run.status];
  step("step-one", firstText, firstStatus);

  if (run.status === "done") {
    step("step-two", "Đã tạo báo cáo", "done");
    message(progress);
    showResult(run);
    return;
  }
  if (run.status === "failed") {
    step("step-two", hasFacts ? "Gặp lỗi" : "Chưa chạy", hasFacts ? "failed" : "");
    message(progress, run.error || "Lượt chạy chưa hoàn tất.", true);
    return;
  }
  const writing = run.status === "writing";
  step("step-two", writing ? "Đang biên tập" : "Chờ Agent 1", writing ? "active" : "");
  message(progress, writing ? "Đang viết báo cáo từ các dữ kiện đã bàn giao." : "Đang đọc và phân loại từng dòng.");
}

function showResult(run) {
  const report = $("report-body");
  const facts = $("facts-body");
  report.replaceChildren();
  facts.replaceChildren();
  $("result-meta").textContent = `${run.line_count} dòng nhật ký · ${run.fact_count} dữ kiện · ${run.model}`;
  $("download-report").href = `/api/runs/${run.id}/bao-cao.md`;
  $("download-facts").href = `/api/runs/${run.id}/du-kien.json`;
  for (const section of run.result.sections) {
    const block = element("section", undefined, "report-section");
    block.append(element("h3", section.title));
    if (section.items.length) {
      const list = element("ul");
      for (const item of section.items) {
        const entry = element("li", item.text + " ");
        entry.append(element("span", `Dòng ${item.line}`, "line-ref"));
        list.append(entry);
      }
      block.append(list);
    } else {
      block.append(element("p", "Chưa ghi nhận trong nhật ký.", "empty"));
    }
    report.append(block);
  }
  const labels = new Map(run.result.sections.map(({ key, title }) => [key, title]));
  for (const fact of run.result.facts) {
    const row = element("article", undefined, "fact");
    row.append(element("strong", `Dòng ${fact.line} · ${labels.get(fact.category)}`),
      element("p", fact.fact), element("p", "Nguồn: " + fact.source, "source"));
    facts.append(row);
  }
  chooseTab("report");
}

function chooseTab(tab) {
  for (const name of ["report", "facts"]) {
    $(`${name}-tab`).setAttribute("aria-pressed", String(name === tab));
    $(`${name}-body`).hidden = name !== tab;
  }
}

function track(id) {
  if (state.active === id) return;
  state.active = id;
  clearTimeout(state.timer);
  updateInput();
  async function poll() {
    if (state.active !== id) return;
    try {
      const run = await request(`/api/runs/${id}`);
      if (state.active !== id) return;
      if (state.current === id) showRun(run);
      if (!isActive(run)) {
        state.active = null;
        updateInput();
        if (state.page === "history") loadHistory();
        return;
      }
    } catch (error) {
      if (state.active !== id) return;
      if (state.current === id) message(progress, "Mất kết nối với máy chủ. Đang thử lại…", true);
      if (error.status === 404) {
        state.active = null;
        updateInput();
        if (state.current === id) message(progress, error.message, true);
        return;
      }
    }
    state.timer = setTimeout(poll, 900);
  }
  poll();
}

async function loadHistory() {
  const list = $("history-list");
  const status = $("history-message");
  try {
    const data = await request("/api/runs");
    list.replaceChildren();
    message(status, data.runs.length ? "" : "Chưa có lượt chạy. Hãy tạo báo cáo từ nhật ký đầu tiên.");
    for (const run of data.runs) {
      const row = element("li");
      const button = element("button");
      button.type = "button";
      const summary = element("span");
      const time = new Date(run.created).toLocaleString("vi-VN");
      summary.append(element("strong", time), element("small", `${run.line_count} dòng · ${run.fact_count} dữ kiện`));
      button.append(summary, element("span", stateLabels[run.status] || run.status, "state"));
      button.addEventListener("click", async () => {
        try {
          const selected = await request(`/api/runs/${run.id}`);
          state.current = selected.id;
          showRun(selected);
          showPage("editor");
          if (selected.status === "done") $("result-title").focus();
          if (isActive(selected)) track(selected.id);
        } catch (error) {
          message(status, error.message, true);
        }
      });
      row.append(button);
      list.append(row);
    }
  } catch (error) {
    message(status, error.message, true);
  }
}

async function resume() {
  const { runs } = await request("/api/runs");
  const active = runs.find(isActive);
  if (active && !state.active) {
    state.current = active.id;
    showRun(active);
    track(active.id);
  }
}

editor.addEventListener("input", () => {
  message(formMessage);
  updateInput();
});

$("sample").addEventListener("click", async () => {
  try {
    const { log } = await loadSample();
    setInput(log, "Đã nạp nhật ký mẫu.");
    editor.focus();
  } catch (error) {
    message(formMessage, error.message, true);
  }
});

$("upload").addEventListener("change", async (event) => {
  const file = event.target.files[0];
  if (!file) return;
  try {
    if (!/\.txt$/i.test(file.name)) throw new Error("Hãy chọn tệp có đuôi .txt.");
    if (file.size > state.limit * 4 + 3) {
      throw new Error(`Tệp quá lớn. Hãy dùng nhật ký tối đa ${state.limit.toLocaleString("vi-VN")} ký tự.`);
    }
    const text = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
    setInput(text, `Đã nạp ${file.name}.`);
  } catch (error) {
    message(formMessage, error instanceof TypeError ? "Không đọc được UTF-8. Hãy lưu tệp dưới dạng UTF-8." : error.message, true);
  } finally {
    event.target.value = "";
  }
});

$("editor-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (submit.disabled) return;
  state.submitting = true;
  updateInput();
  message(formMessage);
  try {
    const data = await request("/api/runs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ log: editor.value }),
    });
    state.current = data.id;
    showRun({ status: "extracting" });
    track(data.id);
  } catch (error) {
    message(formMessage, error.message, true);
    if (error.status === 409) await resume().catch(() => {});
  } finally {
    state.submitting = false;
    updateInput();
  }
});
$("nav-editor").addEventListener("click", () => showPage("editor"));
$("nav-history").addEventListener("click", () => showPage("history"));
$("refresh-history").addEventListener("click", loadHistory);
$("report-tab").addEventListener("click", () => chooseTab("report"));
$("facts-tab").addEventListener("click", () => chooseTab("facts"));
loadSample().catch(() => {});
resume().catch(() => {});
updateInput();
