(() => {
  "use strict";

  const element = id => document.getElementById(id);
  const chat = element("chat-column");
  const stream = element("chat-stream");
  const conversation = element("conversation");
  const form = element("composer-form");
  const selector = element("module-select");
  const input = element("chat-input");
  const inputs = element("module-inputs");
  const submit = element("composer-submit");
  const newChat = element("new-session-btn");
  const status = element("chat-status");
  const drawer = element("process-drawer");
  const drawerStatus = element("drawer-sub");
  const closeButton = element("close-drawer-btn");
  const roomList = element("room-dag");
  const editor = element("room-editor");
  const runSummary = element("run-summary");
  const compact = matchMedia("(max-width: 720px)");
  const storageKey = "dungeonos.pull.grill-session";
  const states = {
    cleared: "Cleared", execution_pending: "Running", exit_failed: "Exit check failed",
    held: "Held", decision_failed: "Decision failed", max_steps_exceeded: "Step limit reached"
  };
  const fileDecoder = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });

  let modules = [];
  let hold = "Loading modules…";
  let session = null;
  let ready = false;
  let busy = false;
  let drawerOwner = null;
  let roomOwner = null;
  let drawerVersion = 0;

  function node(tag, text, className) {
    const result = document.createElement(tag);
    if (text !== undefined) result.textContent = text;
    if (className) result.className = className;
    return result;
  }

  function button(text, className, action) {
    const result = node("button", text, className);
    result.type = "button";
    result.addEventListener("click", action);
    return result;
  }

  function setStatus(text, error = false) {
    status.textContent = text;
    status.classList.toggle("error", error);
  }

  async function api(path, data) {
    const response = await fetch(path, data === undefined ? undefined : {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Dungeon-Request": "1" },
      body: JSON.stringify(data)
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Request failed (" + response.status + ").");
    return result;
  }

  function selectedModule() {
    return modules.find(item => item.id === selector.value);
  }

  function refreshInputs() {
    inputs.replaceChildren();
    const module = selectedModule();
    for (const contract of module?.inputs || []) {
      if (contract.path === module.brief_input_path) continue;
      const label = node("label", contract.path + (contract.pinned ? " (exact reviewed file)" : ""));
      const file = node("input");
      file.type = "file";
      file.required = true;
      file.dataset.path = contract.path;
      label.append(node("br"), file);
      inputs.append(label);
    }
    inputs.hidden = !inputs.children.length;
  }

  function syncControls() {
    const canCompose = ready && !busy && !session && !hold && modules.length > 0;
    newChat.disabled = busy || !ready;
    selector.disabled = input.disabled = submit.disabled = !canCompose;
    for (const file of inputs.querySelectorAll("input")) file.disabled = !canCompose;
    for (const action of conversation.querySelectorAll("[data-write]")) action.disabled = busy;
  }

  function remember(id) {
    try {
      if (id) sessionStorage.setItem(storageKey, id);
      else sessionStorage.removeItem(storageKey);
    } catch {
      setStatus("This browser could not save the chat for reload.", true);
    }
  }

  function closeDrawer(restoreFocus = true) {
    const previous = drawerOwner;
    drawerOwner = null;
    roomOwner = null;
    drawer.hidden = editor.hidden = true;
    drawer.append(editor);
    chat.inert = false;
    previous?.setAttribute("aria-expanded", "false");
    if (restoreFocus) previous?.focus();
  }

  function setSession(record) {
    session = record;
    remember(record.session_id);
    renderSession();
  }

  function action(label, className, handler) {
    const control = button(label, className, handler);
    control.dataset.write = "";
    return control;
  }

  function changeSession(operation, extra, pending) {
    const sessionId = session.session_id;
    return write(pending, async () => {
      const result = await api("/api/grill/" + operation, { session_id: sessionId, ...extra });
      setSession(result.session || result);
    });
  }

  function renderReview(card, actions) {
    const preview = node("details");
    preview.append(node("summary", "Review task and inputs"), node("pre", session.base_brief, "artifact-preview"));
    for (const [path, content] of Object.entries(session.base_inputs || {})) {
      preview.append(node("p", path), node("pre", content, "artifact-preview"));
    }
    for (const decision of Object.values(session.settled || {})) preview.append(node("p", decision.answer));
    card.append(preview);
    actions.append(
      action("Approve brief", "btn-primary", () => changeSession("confirm", { approved: true }, "Approving brief…")),
      action("Reject", "btn-ghost", () => changeSession("confirm", { approved: false }, "Rejecting brief…"))
    );
  }

  function renderSession() {
    conversation.replaceChildren(node("div", session.base_brief, "msg msg-user"));
    const card = node("div", undefined, "msg msg-agent");
    const controls = node("div", undefined, "actions");
    const run = session.downstream_run;
    if (run) {
      const outcome = states[run.status] || run.status;
      card.append(node("p", session.downstream_skill + " · " + outcome));
      if (run.last_error) card.append(node("p", run.last_error, "failure"));
      const pill = button("Process · " + outcome, "process-pill", () => openDrawer(pill, run.run_id));
      pill.setAttribute("aria-controls", drawer.id);
      pill.setAttribute("aria-expanded", "false");
      controls.append(pill);
      if (run.artifacts_url) {
        const outputs = verifiedOutputs(run.run_id, () => card.isConnected);
        card.append(controls, outputs);
      }
    } else if (session.state === "WAITING_FOR_OWNER") {
      for (const question of session.questions_for_owner) {
        card.append(node("p", question.question));
        const choices = node("div", undefined, "actions");
        for (const option of question.options) {
          choices.append(action(option, "btn-ghost", () =>
            changeSession("answer", { answers: { [question.id]: option } }, "Saving answer…")));
        }
        card.append(choices);
      }
    } else if (session.state === "NEEDS_FINAL_CONFIRMATION") {
      card.append(node("p", "Review and approve the brief for " + session.downstream_skill + "."));
      renderReview(card, controls);
    } else if (session.state === "APPROVED") {
      card.append(node("p", "Brief approved. Ready to run " + session.downstream_skill + "."));
      controls.append(action("Run Pathfinder", "btn-primary", () => changeSession("run", {}, "Pathfinder is running…")));
    } else if (session.state === "REJECTED") {
      card.append(node("p", "Brief rejected. Start a new chat to revise the task."));
    } else {
      card.append(node("p", "The brief is held for review."));
      for (const reason of Object.values(session.held || {})) card.append(node("p", reason));
    }
    if (controls.childElementCount && !controls.parentElement) card.append(controls);
    conversation.append(card);
    stream.scrollTop = stream.scrollHeight;
  }

  async function write(pending, operation) {
    if (busy) return;
    busy = true;
    syncControls();
    setStatus(pending);
    try {
      await operation();
      setStatus("");
    } catch (error) {
      setStatus(error.message, true);
    } finally {
      busy = false;
      syncControls();
    }
  }

  function listDetails(target, title, items) {
    if (!items.length) return;
    const list = node("ul");
    for (const item of items) list.append(node("li", item));
    target.append(node("p", title), list);
  }

  function roomEvents(run, id) {
    return (run.trace || []).filter(event => event.room_id === id);
  }

  function openRoomEditor(run, id, room, control, reveal = true) {
    const previous = roomOwner;
    previous?.setAttribute("aria-expanded", "false");
    if (previous === control) {
      roomOwner = null;
      editor.hidden = true;
      return;
    }
    roomOwner = control;
    roomOwner.setAttribute("aria-expanded", "true");
    control.after(editor);
    element("editor-room-title").textContent = room.label || id;
    const detail = element("editor-detail");
    detail.replaceChildren();
    if (room.mission) detail.append(node("p", room.mission));
    const receipts = new Map();
    for (const event of roomEvents(run, id)) {
      const receipt = (event.ok ? "Passed" : "Held") + (event.message ? " · " + event.message : "");
      receipts.set(receipt, (receipts.get(receipt) || 0) + 1);
    }
    listDetails(detail, "Run receipts", Array.from(receipts, ([text, count]) =>
      count > 1 ? text + " (" + count + " attempts)" : text));
    listDetails(detail, "Declared inputs", room.inputs || []);
    listDetails(detail, "Declared outputs", room.outputs || []);
    listDetails(detail, "Gates", (room.checks || []).map(check => check.kind + " · " + check.path));
    editor.hidden = false;
    if (reveal) editor.scrollIntoView({ block: "nearest" });
  }

  function downloadFile(file) {
    const bytes = Uint8Array.from(atob(file.base64), char => char.charCodeAt(0));
    const url = URL.createObjectURL(new Blob([bytes], { type: "application/octet-stream" }));
    const link = node("a");
    link.href = url;
    link.download = file.path.split("/").pop();
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function verifiedOutputs(id, current) {
    const outputs = node("div", undefined, "run-outputs");
    const message = node("p");
    message.setAttribute("role", "status");
    const load = button("Show verified outputs", "btn-ghost", async () => {
      load.disabled = true;
      message.textContent = "Checking saved files…";
      try {
        const result = await api("/api/pathfinder/runs/" + encodeURIComponent(id) + "/artifacts");
        if (!current()) return;
        const files = node("ul");
        for (const file of result.files.filter(item => item.role === "terminal")) {
          const row = node("li");
          row.append(button("Download " + file.path, "btn-ghost", () => downloadFile(file)));
          files.append(row);
        }
        outputs.replaceChildren(node("p", "Verified outputs"), files);
      } catch (error) {
        if (!current()) return;
        message.textContent = error.message;
        load.disabled = false;
      }
    });
    outputs.append(load, message);
    return outputs;
  }


  function andonReceipt(target, receipt) {
    if (receipt.state === "proposal_ready") {
      target.append(node("h3", "Proposal · " + receipt.proposal.strategy),
        node("p", receipt.proposal.reason),
        node("p", "Review the proposal in a separate Test."));
      const usage = receipt.usage || {};
      const tokenRows = [
        ["input_tokens", "input"], ["output_tokens", "output"],
        ["cache_read_input_tokens", "cache read"], ["cache_creation_input_tokens", "cache write"]
      ].filter(([key]) => key in usage).map(([key, label]) => usage[key].toLocaleString() + " " + label);
      if (tokenRows.length) target.append(node("p", "Reported tokens · " + tokenRows.join(" · "), "drawer-sub"));
    } else if (receipt.state === "reserved") {
      target.append(node("p", "A turn is already reserved for this run. Refresh the review to check its receipt."));
    } else {
      target.append(node("p", "The subscription turn ended without a verified proposal.", "failure"));
    }
  }

  function andonReview(run) {
    const panel = node("div");
    const content = node("div", undefined, "run-summary");
    const state = node("p", undefined, "drawer-sub");
    state.setAttribute("role", "status");
    const review = button("Review subscription ANDON", "btn-ghost", async () => {
      review.disabled = true;
      content.replaceChildren();
      state.textContent = "Preparing review…";
      try {
        const preview = await api("/api/pathfinder/andon/preview", { run_id: run.run_id });
        if (!panel.isConnected) return;
        state.textContent = "";
        if (preview.receipt) {
          andonReceipt(content, preview.receipt);
        } else {
          renderAndonApproval(panel, content, state, preview);
        }
      } catch (error) {
        if (panel.isConnected) state.textContent = error.message;
      } finally {
        review.disabled = false;
      }
    });
    panel.append(review, state, content);
    return panel;
  }

  function renderAndonApproval(panel, content, state, preview) {
    const disclosure = node("details");
    disclosure.open = true;
    disclosure.append(node("summary", "Request sent on approval"), node("pre", preview.packet, "artifact-preview"));
    content.append(disclosure);
    if (preview.holds.length) {
      listDetails(content, "Subscription unavailable", preview.holds);
      return;
    }
    const label = node("label", "Subscription route ");
    const route = node("select");
    for (const item of preview.routes) {
      const option = node("option", item.alias + " · " + item.model);
      option.value = item.alias;
      route.append(option);
    }
    label.append(route);
    const approve = button("Request one subscription proposal", "btn-primary", async () => {
      approve.disabled = true;
      route.disabled = true;
      state.textContent = "Requesting a proposal…";
      try {
        const result = await api("/api/pathfinder/andon/request", {
          run_id: preview.run_id, alias: route.value, preview_sha256: preview.preview_sha256
        });
        if (!panel.isConnected || !approve.isConnected) return;
        content.replaceChildren();
        andonReceipt(content, result);
        state.textContent = "";
      } catch (error) {
        if (panel.isConnected && approve.isConnected) state.textContent = error.message;
      }
    });
    content.append(label, approve);
  }


  function usageLine(counts) {
    const text = [counts.calls_attempted + (counts.calls_attempted === 1 ? " attempt" : " attempts")];
    if (counts.input_tokens !== null) text.push(counts.input_tokens.toLocaleString() + " input tokens");
    if (counts.output_tokens !== null) text.push(counts.output_tokens.toLocaleString() + " output tokens");
    if (counts.calls_reported !== counts.calls_attempted) {
      text.push("complete counts for " + counts.calls_reported + " of " + counts.calls_attempted);
    }
    return text.join(" · ");
  }

  function modelUsage(usage) {
    const details = node("details");
    details.append(node("summary", "Pathfinder model usage · " + usageLine(usage)));
    const budget = usage.budget;
    if (budget) {
      const label = budget.exhausted ? "Model call limit reached" : "Model call budget";
      details.append(node("p", label + " · " + usage.calls_attempted + " of " + budget.call_limit));
    }
    const stages = { planner: "Planner", room: "Rooms", goldfish: "Goldfish" };
    for (const [stage, counts] of Object.entries(usage.stages)) {
      details.append(node("p", (stages[stage] || stage) + " · " + usageLine(counts)));
    }
    return details;
  }

  function renderRun(run) {
    drawerStatus.textContent = (states[run.status] || run.status) + " · " + run.run_id;
    const rooms = run.rooms || {};
    const path = (run.path || []).map(id => rooms[id]?.label || id);
    if (path.length) runSummary.append(node("p", "Path · " + path.join(" → ")));
    if (run.last_error) runSummary.append(node("p", run.last_error, "failure"));
    if (run.goldfish?.reviews) {
      runSummary.append(node("p", "Goldfish · " + run.goldfish.reviews + " reviews · " + run.goldfish.rejected + " rejected"));
    }
    if (run.model_usage) runSummary.append(modelUsage(run.model_usage));
    if (run.status === "held" && run.trace?.at(-1)?.action === "ANDON") {
      runSummary.append(andonReview(run));
    }
    runSummary.hidden = !runSummary.childElementCount;
    const failedRoom = run.status === "cleared" ? null :
      (run.trace || []).findLast(event => event.room_id && !event.ok);
    for (const [id, room] of Object.entries(rooms)) {
      const events = roomEvents(run, id);
      const passed = (run.completed_rooms || run.path || []).includes(id);
      const label = passed ? "Passed" : events.length ? "Held" : "Not entered";
      const control = button(undefined, "room-node", () => openRoomEditor(run, id, room, control));
      control.append(node("span", room.label || id),
        node("small", label + (room.station_id ? " · 0t" : "")));
      if (room.requires_completed_rooms?.length) {
        const parents = room.requires_completed_rooms.map(parent => rooms[parent]?.label || parent);
        control.append(node("small", "After " + parents.join(", "), "dependencies"));
      }
      control.setAttribute("aria-controls", editor.id);
      control.setAttribute("aria-expanded", "false");
      const row = node("li");
      row.append(control);
      roomList.append(row);
      if (id === failedRoom?.room_id) openRoomEditor(run, id, room, control, false);
    }
  }

  async function openDrawer(owner, id) {
    if (drawerOwner === owner) return closeDrawer();
    closeDrawer(false);
    drawerOwner = owner;
    owner.setAttribute("aria-expanded", "true");
    const version = ++drawerVersion;
    const current = () => drawerOwner === owner && drawerVersion === version;
    drawerStatus.textContent = "Loading process…";
    runSummary.replaceChildren();
    roomList.replaceChildren();
    runSummary.hidden = true;
    drawer.hidden = false;
    drawer.scrollTop = 0;
    chat.inert = compact.matches;
    closeButton.focus();
    try {
      const run = await api("/api/pathfinder/runs/" + encodeURIComponent(id));
      if (current()) renderRun(run);
    } catch (error) {
      if (current()) drawerStatus.textContent = error.message;
    }
  }

  form.addEventListener("submit", event => {
    event.preventDefault();
    if (busy || session || hold) return;
    const task = input.value.trim();
    if (!task) return;
    const module = selectedModule();
    if (!module) return;
    write("Preparing brief…", async () => {
      const files = {};
      for (const file of inputs.querySelectorAll("input")) {
        files[file.dataset.path] = fileDecoder.decode(await file.files[0].arrayBuffer());
      }
      const record = await api("/api/grill/start", { task, module: module.id, inputs: files });
      form.reset();
      refreshInputs();
      setSession(record);
    });
  });
  selector.addEventListener("change", refreshInputs);
  closeButton.addEventListener("click", () => closeDrawer());
  compact.addEventListener("change", () => { chat.inert = !drawer.hidden && compact.matches; });
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && !drawer.hidden) closeDrawer();
  });
  newChat.addEventListener("click", () => {
    closeDrawer(false);
    session = null;
    remember(null);
    conversation.replaceChildren();
    form.reset();
    refreshInputs();
    syncControls();
    setStatus(hold);
    input.focus();
  });

  async function initialize() {
    try {
      const catalog = await api("/api/grill/modules");
      modules = catalog.modules;
      hold = modules.length ? (catalog.hold || "") : "No Pathfinder modules are configured.";
      for (const module of modules) {
        const option = node("option", module.id);
        option.value = module.id;
        selector.append(option);
      }
      refreshInputs();
      setStatus(hold);
    } catch (error) {
      hold = error.message;
      setStatus(hold, true);
    }
    try {
      const saved = sessionStorage.getItem(storageKey);
      if (saved) setSession(await api("/api/grill/" + encodeURIComponent(saved)));
    } catch (error) {
      setStatus("Could not restore the chat. " + error.message, true);
    } finally {
      ready = true;
      syncControls();
    }
  }

  initialize();
})();
