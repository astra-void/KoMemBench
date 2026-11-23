"use strict";

const $ = (id) => document.getElementById(id);
const labels = {approve: "승인", reject: "거절", unsure: "잘 모르겠음"};
const states = {pass: "규칙 통과", review: "직접 확인", fail: "오류 발견"};
const fragment = new URLSearchParams(location.hash.slice(1));
if (fragment.has("session")) {
  sessionStorage.setItem("review-session", fragment.get("session"));
  history.replaceState(null, "", location.pathname);
}
const token = sessionStorage.getItem("review-session") || "";
let reviewer = localStorage.getItem("gold-reviewer") || "";
let active = null;
let queue = [];
let dirty = false;
let busy = false;
let timer;
let writes = Promise.resolve();
$("reviewer").value = reviewer;

function setBusy(value) {
  busy = value;
  // Freeze the outgoing draft until the next question has finished rendering.
  // Autosave alone keeps editing available and tracks edits made during a write.
  $("notes").disabled = value;
  $("save-notes").disabled = value;
  for (const button of $("decision-form").querySelectorAll("button")) button.disabled = value;
}

function text(id, value) { $(id).textContent = value; }
function displayAnswer(value) {
  return value === null ? "답할 수 없음" : Array.isArray(value) ? value.join(" · ") : String(value);
}
function time(value) { return new Date(value).toLocaleString("ko-KR", {hour12: false}); }
function error(err) {
  $("error").hidden = false;
  text("error", err.message || String(err));
  text("status", "저장 또는 불러오기를 완료하지 못했습니다.");
}
function clearError() { $("error").hidden = true; }
async function api(path, options = {}) {
  const response = await fetch(path, {...options, headers: {
    "X-Review-Token": token, ...options.headers,
  }});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "연결을 확인하고 다시 시도해 주세요.");
  return result;
}
function node(tag, content, className) {
  const el = document.createElement(tag);
  if (content !== undefined) el.textContent = content;
  if (className) el.className = className;
  return el;
}
function renderMessages(container, messages) {
  const fragment = document.createDocumentFragment();
  for (const message of messages) {
    const item = node("div", undefined, `message${message.is_evidence ? " evidence" : ""}`);
    const meta = node("div", undefined, "message-meta");
    meta.append(node("strong", message.speaker), node("span", `${message.turn}번 발화 · ${time(message.timestamp)}`));
    if (message.is_evidence) meta.append(node("span", "제안 근거", "evidence-label"));
    item.append(meta, node("p", message.text));
    fragment.append(item);
  }
  $(container).replaceChildren(fragment);
}
function renderDialogue() {
  const query = $("dialogue-search").value.trim().toLocaleLowerCase();
  const messages = active.dialogue.filter(m => !query || `${m.speaker} ${m.text} ${m.turn}`.toLocaleLowerCase().includes(query));
  text("search-count", `${messages.length}개 발화${query ? "를 찾았습니다." : "가 이 관점에서 허용됩니다."}`);
  renderMessages("dialogue", messages);
}
function renderQuestion(detail, focus) {
  active = detail;
  dirty = false;
  $("review").hidden = false;
  $("empty").hidden = true;
  text("split", `${detail.split.toUpperCase()} · 비공개`);
  text("position", `현재 목록 ${queue.findIndex(r => r.question_id === detail.question_id) + 1} / ${queue.length}`);
  text("risk-label", detail.human_disagreement ? "검토자 판단 불일치" : detail.diagnostics.auto_clear ? "자동 규칙 통과 · 사람 검토 전" : "확인이 필요한 문항");
  text("question", detail.question);
  text("scope", `기준: ${detail.evaluation_turn}번 발화까지 (포함) · ${time(detail.cutoff_timestamp)}\n관점: ${detail.perspective}`);
  text("risk-reasons", detail.diagnostics.reasons.length ? `먼저 살펴볼 이유: ${detail.diagnostics.reasons.join(" · ")}` : "");
  text("answer", displayAnswer(detail.answer));
  text("variants", detail.variants.length ? `같은 답으로 제안된 표현: ${detail.variants.map(displayAnswer).join(" / ")}` : "");
  text("explanation", detail.explanation);
  text("reading-tip", detail.reading_tip);
  renderMessages("evidence", detail.evidence);
  if (!detail.evidence.length) {
    text("evidence", detail.answerable ? "사용 가능한 제안 근거가 없습니다. 자동 점검의 오류를 확인해 주세요." : "‘답할 수 없음’ 제안에는 정답 근거가 없습니다. 관련 문맥과 허용 대화 전체에서 단서를 확인해 주세요.");
  }
  renderMessages("context", detail.context);
  $("context-details").open = false;
  $("dialogue-details").open = false;
  $("dialogue-search").value = "";
  $("dialogue").replaceChildren();
  text("search-count", "");
  text("dialogue-summary", `허용 대화 전체 ${detail.dialogue.length}개 발화 보기`);
  const checkNodes = [];
  for (const check of Object.values(detail.diagnostics.checks)) {
    const item = node("li");
    item.append(node("span", states[check.status], `check-state ${check.status}`), node("strong", check.name), node("p", check.explanation));
    checkNodes.push(item);
  }
  $("checks").replaceChildren(...checkNodes);
  text("blind-answer", `제안 답을 보지 않은 규칙 추출 결과: ${displayAnswer(detail.diagnostics.blind_answer)}. 전체 대사가 반환되면 단어 추출에 실패한 것입니다.`);
  const alternatives = detail.diagnostics.checks.alternatives.alternatives;
  $("alternatives").replaceChildren(...alternatives.map(row => node("p", `${row.turn}번 발화: ${displayAnswer(row.answer)} (관련 단어로 찾은 후보이며 정답 판정이 아닙니다.)`, "alternative")));
  if (!alternatives.length) text("alternatives", "규칙으로 찾은 다른 답 후보가 없습니다. 대안이 없다는 증명은 아닙니다.");
  const mine = detail.mine;
  $("notes").value = mine?.notes || "";
  text("saved-decision", mine?.decision ? `내 결정: ${labels[mine.decision]} · ${time(mine.decision_at)}` : "내 결정: 아직 결정하지 않음");
  const others = detail.reviews.filter(r => r.reviewer.toLocaleLowerCase() !== reviewer.toLocaleLowerCase());
  text("other-reviews", others.length ? `다른 검토 기록: ${others.map(r => `${r.reviewer} — ${labels[r.decision]}`).join(" / ")}` : "");
  localStorage.setItem("gold-last-question", detail.question_id);
  for (const item of $("queue").children) item.setAttribute("aria-current", String(item.dataset.id === detail.question_id));
  if (focus) $("question").focus();
}
async function openQuestion(id, focus = true) {
  const result = await api(`/api/question?${new URLSearchParams({id, reviewer})}`);
  renderQuestion(result, focus);
}
async function navigate(id) {
  if (busy) return;
  setBusy(true);
  try { await flushNotes(); await openQuestion(id); clearError(); }
  catch (err) { error(err); }
  finally { setBusy(false); }
}
async function loadQueue(preferId = null, focus = false) {
  const params = new URLSearchParams({reviewer, mode: $("mode").value, seed: $("seed").value, size: $("sample-size").value});
  const result = await api(`/api/queue?${params}`);
  queue = result.rows;
  const totals = result.totals;
  text("progress-text", `${result.total - totals.pending} / ${result.total} 결정 · 승인 ${totals.approve} · 거절 ${totals.reject} · 잘 모르겠음 ${totals.unsure}`);
  $("progress").max = result.total;
  $("progress").value = result.total - totals.pending;
  text("queue-description", $("mode").value === "sample" ? `자동 규칙 통과 ${result.auto_clear_count}문항 중 ${queue.length}문항 추첨 · 추첨 번호 ${result.sample_seed}. 사람 승인 여부와 무관한 표본입니다.` : "오류·판단 불일치·복잡한 문항부터 보여 드립니다.");
  const buttons = queue.map((row) => {
    const button = node("button", undefined, "queue-item");
    button.type = "button";
    button.dataset.id = row.question_id;
    button.append(node("span", `${row.split.toUpperCase()} · ${row.decision ? labels[row.decision] : "미결정"} · ${row.question}`));
    if (row.reasons.length) button.append(node("small", row.reasons.join(" · ")));
    button.addEventListener("click", () => navigate(row.question_id));
    return button;
  });
  $("queue").replaceChildren(...buttons);
  if (!queue.length) {
    active = null;
    $("review").hidden = true;
    $("empty").hidden = false;
    text("empty-help", $("mode").value === "sample" ? "자동 통과 문항이 없다면 아직 결정하지 않은 문항 목록에서 검토해 주세요." : "다른 목록을 선택해 주세요. 모두 검토했다면 전체 문항에서 기록을 확인하거나 진행 요약을 저장할 수 있습니다.");
    return;
  }
  const id = queue.some(row => row.question_id === preferId) ? preferId : queue[0].question_id;
  await openQuestion(id, focus);
}
function requireIdentity() {
  if (reviewer) return true;
  text("status", "먼저 검토자 이름을 입력하고 ‘시작 / 이어하기’를 눌러 주세요.");
  $("reviewer").focus();
  $("identity-form").reportValidity();
  return false;
}
function save(action) {
  // Serialize writes so autosave and explicit decisions use consecutive revisions.
  const task = async () => {
    if (!active) return;
    if (!requireIdentity()) throw new Error("검토자 이름을 등록한 뒤 다시 저장해 주세요. 메모는 화면에 남아 있습니다.");
    const target = active;
    const notes = $("notes").value;
    const payload = {question_id: target.question_id, artifact_hash: target.artifact_hash,
      reviewer, revision: target.mine?.revision || 0, action, notes};
    const result = await api("/api/review", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)});
    if (active === target) {
      target.mine = result;
      dirty = $("notes").value !== notes;
      text("saved-decision", result.decision ? `내 결정: ${labels[result.decision]} · ${time(result.decision_at)}` : "내 결정: 아직 결정하지 않음");
    }
    text("status", `${action === "draft" ? "메모를" : `${labels[action]} 결정을`} 저장했습니다 · ${time(result.created_at)}`);
    clearError();
  };
  writes = writes.catch(() => {}).then(task);
  return writes;
}
async function flushNotes() {
  clearTimeout(timer);
  await writes;
  if (dirty) await save("draft");
  if (dirty) throw new Error("저장 중 메모가 바뀌었습니다. 저장을 마친 뒤 다시 이동해 주세요.");
}
$("notes").addEventListener("input", () => {
  dirty = true;
  clearTimeout(timer);
  text("status", "메모 변경됨 · 저장 대기 중");
  if (reviewer) timer = setTimeout(() => save("draft").catch(error), 900);
});
$("identity-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (busy) return;
  setBusy(true);
  try {
    // A first-time reviewer can attach the notes currently on screen to their name.
    if (reviewer) await flushNotes();
    const initialNotes = !reviewer && dirty ? $("notes").value : null;
    reviewer = $("reviewer").value.trim();
    if (!reviewer) throw new Error("검토자 이름을 입력해 주세요.");
    localStorage.setItem("gold-reviewer", reviewer);
    if (initialNotes !== null && active) {
      // Load this identity's revision before writing, preserving optimistic locking.
      active.mine = (await api(`/api/question?${new URLSearchParams({id: active.question_id, reviewer})}`)).mine;
      $("notes").value = initialNotes;
      await save("draft");
    }
    await loadQueue(active?.question_id || localStorage.getItem("gold-last-question"));
    text("status", `${reviewer} 님의 기록을 불러왔습니다.`);
    clearError();
  } catch (err) { error(err); }
  finally { setBusy(false); }
});
$("mode").addEventListener("change", () => { $("sampling").hidden = $("mode").value !== "sample"; });
$("queue-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (busy) return;
  setBusy(true);
  try { await flushNotes(); await loadQueue(null, true); clearError(); }
  catch (err) { error(err); }
  finally { setBusy(false); }
});
$("decision-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (busy || !active || !requireIdentity()) return;
  const action = event.submitter?.value;
  if (!Object.hasOwn(labels, action)) return;
  setBusy(true);
  try {
    clearTimeout(timer);
    await writes;
    const index = queue.findIndex(row => row.question_id === active.question_id);
    const next = queue[index + 1]?.question_id;
    await save(action);
    await flushNotes();
    await loadQueue(next, true);
  } catch (err) { error(err); }
  finally { setBusy(false); }
});
$("save-notes").addEventListener("click", async () => {
  if (busy || !requireIdentity()) return;
  setBusy(true);
  try { clearTimeout(timer); await save("draft"); }
  catch (err) { error(err); }
  finally { setBusy(false); }
});
$("dialogue-details").addEventListener("toggle", () => { if ($("dialogue-details").open && active) renderDialogue(); });
$("dialogue-search").addEventListener("input", renderDialogue);
$("export-summary").addEventListener("click", async () => {
  try {
    await flushNotes();
    const summary = await api(`/api/summary?${new URLSearchParams({reviewer})}`);
    const blob = new Blob([JSON.stringify(summary, null, 2) + "\n"], {type: "application/json"});
    const url = URL.createObjectURL(blob);
    const link = node("a");
    link.href = url;
    link.download = "komembench-review-progress.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    text("status", "공유용 진행 요약을 저장했습니다. 정답과 메모는 포함되지 않습니다.");
  } catch (err) { error(err); }
});
window.addEventListener("beforeunload", event => {
  if (dirty) { event.preventDefault(); event.returnValue = ""; }
});
loadQueue(localStorage.getItem("gold-last-question")).then(() => {
  text("status", reviewer ? `${reviewer} 님의 검토를 이어갑니다.` : "이름을 입력하고 검토를 시작해 주세요. 문항은 먼저 읽어 볼 수 있습니다.");
}).catch(error);
