"use strict";
(function () {
  const $ = (id) => document.getElementById(id);
  const el = (tag, text, cls) => {
    const n = document.createElement(tag);
    if (text !== undefined && text !== null) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  };

  let lastRouted = null;
  let lastPfRunId = null;
  let electedSeed = null;
  let pfBusy = false;

  function routedSeed() {
    const seed = lastRouted?.pathfinder_seed;
    return lastRouted?.planning_required === false && lastRouted.can_elect_pathfinder === true && seed?.board_id
      ? seed : null;
  }

  function nativeBoard() {
    const rooms = window.dungeonBoardEditor?.getMap()?.rooms;
    return Boolean(rooms?.length && rooms.every(room => room.station_id));
  }

  function canRunPathfinder() {
    const board = window.dungeonBoardEditor?.getMap();
    return Boolean(electedSeed && board?.dungeon_id === electedSeed.dungeon_id &&
      board.revision_id === electedSeed.board_revision_id &&
      $("pf-goal")?.value.trim() === electedSeed.goal);
  }

  function updateRoutingControls() {
    for (const id of ["route-open-board", "route-elect-pf"]) {
      if ($(id)) $(id).disabled = pfBusy || !routedSeed();
    }
    const native = nativeBoard();
    if ($("pf-task-control")) $("pf-task-control").hidden = native;
    if ($("pf-steps-control")) $("pf-steps-control").hidden = native;
    if ($("pf-run-btn")) {
      $("pf-run-btn").disabled = pfBusy || !canRunPathfinder();
      $("pf-run-btn").textContent = native ? "Continue to request inputs" : "Run Pathfinder on Active Board";
    }
  }

  async function api(path, data) {
    const res = await fetch(
      path,
      data
        ? {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-Dungeon-Request": "1" },
            body: JSON.stringify(data),
          }
        : {}
    );
    const body = await res.json();
    if (!res.ok) throw Error(body.error || "Request failed");
    return body;
  }

  async function openBoardAndSwitch(boardId) {
    if (boardId && boardId !== "active") {
      await api("/api/dungeon-map/open", { board_id: boardId });
    }
    if (window.switchDungeonView) window.switchDungeonView("board");
    if (window.refreshDungeonBoard) await window.refreshDungeonBoard();
  }

  function renderRouteResult(data) {
    lastRouted = data;
    electedSeed = null;
    const status = $("route-status");
    if (status) {
      status.textContent = `${data.recommended_mode.toUpperCase()} (${data.confidence}) · ${data.reason}`;
    }
    const card = $("route-card");
    if (card) card.hidden = false;
    const pre = $("route-json");
    if (pre) pre.textContent = JSON.stringify(data, null, 2);
    if (data.planning_required && $("pf-status")) {
      $("pf-status").textContent = "Planning required: no relevant saved board is selected. Catalogue suggestions remain untested.";
    }
    updateRoutingControls();
  }

  async function electRoutedBoard() {
    const routing = lastRouted;
    const seed = routedSeed();
    if (!seed) return;
    await openBoardAndSwitch(seed.board_id);
    if (lastRouted !== routing) return;
    const board = window.dungeonBoardEditor?.getMap();
    if (board?.dungeon_id !== seed.dungeon_id || !board.revision_id) throw Error("The selected board changed. Route the current goal again.");
    if ($("pf-goal")) $("pf-goal").value = seed.goal;
    electedSeed = { ...seed, board_revision_id: board.revision_id };
    updateRoutingControls();
    if ($("pf-status")) $("pf-status").textContent = nativeBoard()
      ? "Review the request inputs before running the selected script rooms."
      : "Relevant board selected for this goal. Execution still requires actual inputs and unchanged gates.";
    if (window.dungeonHUD && $("pf-panel")) window.dungeonHUD.showPopup("Pathfinder", $("pf-panel"));
  }

  async function refreshPfRuns() {
    const sel = $("pf-runs-select");
    if (!sel) return;
    const data = await api("/api/pathfinder/runs");
    const prev = sel.value;
    sel.replaceChildren();
    for (const run of data.runs || []) {
      const opt = el(
        "option",
        `${run.run_id} · ${run.status} (${run.steps} steps, ${run.rollbacks} rollbacks)`
      );
      opt.value = run.run_id;
      sel.append(opt);
    }
    if (lastPfRunId && (data.runs || []).some((r) => r.run_id === lastPfRunId)) {
      sel.value = lastPfRunId;
    } else if (prev && (data.runs || []).some((r) => r.run_id === prev)) {
      sel.value = prev;
    }
    if (sel.value) {
      await loadPfRun(sel.value);
    }
  }

  async function loadPfRun(runId) {
    if (!runId) return;
    const data = await api("/api/pathfinder/runs/" + runId);
    lastPfRunId = data.run_id;
    const status = $("pf-status");
    if (status) {
      const clones = (data.clone_methods || []).join(", ") || "none";
      status.textContent = `${data.run_id} · ${data.status} · steps=${data.steps} · rollbacks=${data.rollbacks} · handoffs=${data.info_handoffs} · clones=${clones}`;
    }
    const trace = $("pf-trace");
    if (trace) trace.textContent = JSON.stringify(data, null, 2);
  }

  async function refreshRetrievals() {
    const sum = $("ret-summary");
    const evBox = $("ret-events");
    const noteBox = $("ret-notes");
    if (!evBox && !noteBox) return;
    const data = await api("/api/retrievals");
    if (sum) {
      sum.textContent = `Total retrievals: ${data.total_retrievals} (Librarian: ${data.librarian_hits}, Researcher: ${data.researcher_hits}, Gate failures: ${data.gate_failures}, Promoted notes: ${data.promoted_count})`;
    }
    if (evBox) {
      evBox.replaceChildren();
      for (const ev of (data.events || []).slice(0, 12)) {
        const card = el("article", "", "phase-card");
        const stateTag = ev.gate_passed ? "PASS" : "GATE_FAIL";
        card.append(
          el("h4", `${ev.role.toUpperCase()} · ${ev.stage} · ${stateTag}`),
          el("p", ev.query),
          el("p", ev.gate_passed ? `Sources: ${(ev.sources || []).join(", ")}` : `Failure: ${ev.gate_failure}`, "muted")
        );
        if (ev.gate_passed && !ev.promoted_to_librarian) {
          const btn = el("button", "Promote to Librarian");
          btn.type = "button";
          btn.onclick = async () => {
            try {
              await api("/api/retrievals/promote", { event_id: ev.event_id });
              await refreshRetrievals();
            } catch (err) {
              if (sum) sum.textContent = err.message;
            }
          };
          card.append(btn);
        } else if (ev.promoted_to_librarian) {
          card.append(el("p", "Promoted to local Librarian index", "muted"));
        }
        evBox.append(card);
      }
    }
    if (noteBox) {
      noteBox.replaceChildren();
      for (const note of (data.librarian_notes || []).slice(0, 8)) {
        const card = el("article", "", "phase-card");
        card.append(
          el("h4", `${note.note_id} · ${note.title}`),
          el("p", `Tags: ${note.topic_tags}`, "muted"),
          el("pre", note.content)
        );
        noteBox.append(card);
      }
    }
  }

  window.refreshPathfinderPanel = refreshPfRuns;
  window.refreshRetrievalTelemetry = refreshRetrievals;

  const routeForm = $("route-form");
  if (routeForm) {
    for (const id of ["route-prompt", "route-mode"]) {
      $(id)?.addEventListener("input", () => {
        lastRouted = null;
        electedSeed = null;
        updateRoutingControls();
      });
    }
    routeForm.onsubmit = async (e) => {
      e.preventDefault();
      try {
        const prompt = $("route-prompt").value;
        const data = await api("/api/prompt/route", {
          prompt,
          mode: $("route-mode").value,
        });
        if ($("route-prompt").value === prompt) renderRouteResult(data);
      } catch (err) {
        if ($("route-status")) $("route-status").textContent = err.message;
      }
    };
  }

  const openBoardBtn = $("route-open-board");
  if (openBoardBtn) {
    openBoardBtn.onclick = async () => {
      try {
        await electRoutedBoard();
      } catch (err) {
        if ($("route-status")) $("route-status").textContent = err.message;
      }
    };
  }

  const electPfBtn = $("route-elect-pf");
  if (electPfBtn) {
    electPfBtn.onclick = async () => {
      try {
        await electRoutedBoard();
      } catch (err) {
        if ($("route-status")) $("route-status").textContent = err.message;
      }
    };
  }

  const pfRunBtn = $("pf-run-btn");
  if (pfRunBtn) {
    pfRunBtn.onclick = async () => {
      if (!canRunPathfinder()) {
        if ($("pf-status")) $("pf-status").textContent = "Route this goal and deliberately select a relevant board before running Pathfinder.";
        updateRoutingControls();
        return;
      }
      if (nativeBoard()) {
        try {
          window.dungeonRequestDesk.focusPathfinder(electedSeed.goal, window.dungeonBoardEditor.getMap());
        } catch (err) {
          if ($("pf-status")) $("pf-status").textContent = err.message;
        }
        return;
      }
      pfBusy = true;
      updateRoutingControls();
      if ($("pf-status")) $("pf-status").textContent = "Running Pathfinder Scout with APFS checkpoints…";
      try {
        const res = await api("/api/pathfinder/run", {
          board_id: electedSeed.board_id,
          goal: electedSeed.goal,
          task_input: $("pf-task-input")?.value || "",
          max_steps: parseInt($("pf-max-steps")?.value || "12", 10) || 12,
        });
        lastPfRunId = res.run_id;
        await refreshPfRuns();
        await loadPfRun(res.run_id);
        await refreshRetrievals();
      } catch (err) {
        if ($("pf-status")) $("pf-status").textContent = err.message;
      } finally {
        pfBusy = false;
        updateRoutingControls();
      }
    };
  }

  $("pf-goal")?.addEventListener("input", updateRoutingControls);
  document.addEventListener("dungeon-board-updated", event => {
    if (electedSeed && (event.detail?.dungeon_id !== electedSeed.dungeon_id ||
        event.detail?.revision_id !== electedSeed.board_revision_id)) electedSeed = null;
    updateRoutingControls();
  });
  updateRoutingControls();

  const pfCrystBtn = $("pf-crystallize-btn");
  if (pfCrystBtn) {
    pfCrystBtn.onclick = async () => {
      const rid = $("pf-runs-select")?.value || lastPfRunId;
      if (!rid) return;
      try {
        const res = await api("/api/pathfinder/crystallize", { run_id: rid });
        if ($("pf-status")) {
          $("pf-status").textContent = `Crystallized ${rid} into static board ${res.crystallized_board_id} (${res.verified_path.join(" -> ")}).`;
        }
        if (window.refreshDungeonBoard) await window.refreshDungeonBoard();
      } catch (err) {
        if ($("pf-status")) $("pf-status").textContent = err.message;
      }
    };
  }

  const pfSel = $("pf-runs-select");
  if (pfSel) pfSel.onchange = () => loadPfRun(pfSel.value).catch(() => {});

  const topoRefresh = $("topo-refresh");
  if (topoRefresh) topoRefresh.addEventListener("click", () => refreshRetrievals().catch(() => {}));

  for (const btn of document.querySelectorAll("nav button")) {
    btn.addEventListener("click", () => {
      if (btn.dataset.view === "board") refreshPfRuns().catch(() => {});
      if (btn.dataset.view === "topologies") refreshRetrievals().catch(() => {});
    });
  }

  refreshPfRuns().catch(() => {});
  refreshRetrievals().catch(() => {});

  // Decision Web & System 1 Goal Directions
  function renderDirections(data) {
    const box = $("route-directions-cards");
    if (!box) return;
    box.replaceChildren();
    const status = $("route-status");
    if (status) {
      status.textContent = `Selected: ${data.selected_route_id} (${data.reranked_by}) · ${data.rerank_rationale}`;
    }
    for (const r of data.routes || []) {
      const card = el("article", "", "phase-card");
      const badge = r.route_id === data.selected_route_id ? " · RECOMMENDED" : "";
      card.append(
        el("h4", `${r.label}${badge}`),
        el("p", r.nodes.join(" -> ")),
        el("p", `Est. P(pass): ${(r.estimated_pass_prob * 100).toFixed(1)}% · Cost: ${r.total_cost} · Reinforced edges: ${r.reinforced_edge_count}`, "muted"),
        el("p", `Runner: ${r.recommended_runner} · Tiers: ${r.steps.map((s) => `${s.node_id}:${s.mastery_tier}`).join(", ")}`, "muted")
      );
      const acts = el("div", "", "draft-actions");
      const loadBtn = el("button", "Load Route on DungeonBoard");
      loadBtn.type = "button";
      loadBtn.onclick = async () => {
        try {
          const mat = await api("/api/web/materialize", { route_nodes: r.nodes, nodes: r.nodes, goal: data.goal });
          await openBoardAndSwitch(mat.board_id);
        } catch (err) {
          if (status) status.textContent = err.message;
        }
      };
      const pfBtn = el("button", "Open in Pathfinder");
      pfBtn.type = "button";
      pfBtn.onclick = async () => {
        try {
          const mat = await api("/api/web/materialize", { route_nodes: r.nodes, nodes: r.nodes, goal: data.goal });
          if ($("pf-goal")) $("pf-goal").value = data.goal;
          await openBoardAndSwitch(mat.board_id);
        } catch (err) {
          if (status) status.textContent = err.message;
        }
      };
      acts.append(loadBtn, pfBtn);
      card.append(acts);
      box.append(card);
    }
  }

  async function refreshNextLogicalRooms(nodeId) {
    const passBox = $("b-next-pass");
    const failBox = $("b-next-fail");
    if (!passBox || !failBox || !nodeId) return;
    try {
      const [pRes, fRes] = await Promise.all([
        api("/api/web/next", { node_id: nodeId, outcome: "pass", goal: $("pf-goal")?.value || "", limit: 5 }),
        api("/api/web/next", { node_id: nodeId, outcome: "fail", goal: $("pf-goal")?.value || "", limit: 4 }),
      ]);
      for (const [box, res] of [[passBox, pRes], [failBox, fRes]]) {
        box.replaceChildren();
        for (const br of res.branches || []) {
          const btn = el("button", `+ ${br.to_label} (${(br.p_pass * 100).toFixed(0)}% · ${br.mastery_tier})`, "dep-chip");
          btn.type = "button";
          btn.onclick = () => {
            if (window.addBranchRoomFromWeb) window.addBranchRoomFromWeb(br).catch(() => {});
          };
          box.append(btn);
        }
      }
    } catch (_err) {
      passBox.replaceChildren();
      failBox.replaceChildren();
    }
  }

  async function refreshWebTelemetry() {
    const sum = $("web-prog-summary");
    const cards = $("web-prog-cards");
    const edgesPre = $("web-edge-list");
    if (!cards && !edgesPre) return;
    const data = await api("/api/web/telemetry");
    if (sum) {
      sum.textContent = `Path runs: ${data.total_path_runs} · Reinforced edges: ${data.total_edges} · Tracked skills/rooms: ${data.total_progressions}`;
    }
    if (cards) {
      cards.replaceChildren();
      for (const prog of (data.progressions || []).slice(0, 12)) {
        const card = el("article", "", "phase-card");
        card.append(
          el("h4", `${prog.node_id} · ${prog.mastery_tier}`),
          el("p", `Stage: ${prog.stage} (${prog.kind}) · XP: ${prog.xp} · Streak: ${prog.streak}`, "muted"),
          el("p", `Clears: ${prog.clears}/${prog.attempts} · Rollbacks: ${prog.rollbacks}`, "muted")
        );
        cards.append(card);
      }
    }
    if (edgesPre) {
      edgesPre.textContent = JSON.stringify((data.edges || []).slice(0, 12), null, 2);
    }
  }

  window.refreshNextLogicalRooms = refreshNextLogicalRooms;
  window.refreshWebTelemetry = refreshWebTelemetry;

  const dirBtn = $("route-directions-btn");
  if (dirBtn) {
    dirBtn.onclick = async () => {
      const goal = $("route-prompt")?.value.trim();
      if (!goal) {
        if ($("route-status")) $("route-status").textContent = "Enter a prompt or objective first.";
        return;
      }
      dirBtn.disabled = true;
      try {
        const data = await api("/api/web/directions", {
          goal,
          use_system1_rerank: Boolean($("route-use-s1")?.checked),
        });
        renderDirections(data);
      } catch (err) {
        if ($("route-status")) $("route-status").textContent = err.message;
      } finally {
        dirBtn.disabled = false;
      }
    };
  }

  const topoRefresh2 = $("topo-refresh");
  if (topoRefresh2) topoRefresh2.addEventListener("click", () => refreshWebTelemetry().catch(() => {}));
  for (const btn of document.querySelectorAll("nav button")) {
    btn.addEventListener("click", () => {
      if (btn.dataset.view === "topologies") refreshWebTelemetry().catch(() => {});
    });
  }
  refreshWebTelemetry().catch(() => {});

})();
