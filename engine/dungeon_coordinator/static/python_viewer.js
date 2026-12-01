/* Python Runs panel & Room @room/@transform Python code inspector for the dungeonOS viewer. */
(function () {
  "use strict";

  function escHtml(s) {
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatRoomAsPython(room) {
    if (!room || !room.id) return "# Select a room on the board to view its Python definition.";
    var isScript = Boolean(room.station_id);
    var inputs = JSON.stringify(room.inputs || []);
    var outs = room.outputs || [];
    var writes = outs.length === 1 ? JSON.stringify(outs[0]) : JSON.stringify(outs);
    var checks = room.checks || [];
    var locks = checks
      .map(function (c) {
        var extra = c.path && c.path !== (outs[0] || "") ? ", path=" + JSON.stringify(c.path) : "";
        return "lock(" + JSON.stringify(c.kind) + ", " + JSON.stringify(c.expected) + extra + ")";
      })
      .join(", ");
    var lines = [];
    if (isScript) {
      lines.push("@transform(" + JSON.stringify(room.id) + ", " + JSON.stringify(room.station_id) + ",");
      lines.push("           reads=" + inputs + ", writes=" + writes + ",");
      lines.push("           gate=[" + locks + "])");
      lines.push("def " + String(room.id).replace(/[^A-Za-z0-9_]/g, "_") + "(inp): ...");
    } else {
      var modelArg = room.model ? ", model=" + JSON.stringify(room.model) : "";
      lines.push("@room(" + JSON.stringify(room.id) + modelArg + ",");
      lines.push("      reads=" + inputs + ", writes=" + writes + ",");
      lines.push("      gate=[" + locks + "])");
      lines.push("def " + String(room.id).replace(/[^A-Za-z0-9_]/g, "_") + "(inp):");
      if (room.mission) {
        lines.push('    """' + String(room.mission).replace(/"""/g, '\\"\\"\\"') + '"""');
      } else {
        lines.push("    pass");
      }
    }
    return lines.join("\n");
  }

  function mountPythonRunsPanel() {
    var runView = document.getElementById("run-view");
    if (!runView || document.getElementById("python-runs-panel")) return;
    var sec = document.createElement("section");
    sec.id = "python-runs-panel";
    sec.innerHTML =
      '<div class="section-head"><h2>Python Runs (open-run &amp; GraphRAG)</h2>' +
      '<button id="py-runs-refresh" type="button">Refresh Runs</button></div>' +
      '<div id="py-runs-body" class="muted">Loading Python runs...</div>';
    runView.appendChild(sec);

    async function refreshRuns() {
      var body = document.getElementById("py-runs-body");
      if (!body) return;
      try {
        var r = await fetch("/api/programs/runs");
        if (!r.ok) throw new Error("HTTP " + r.status);
        var data = await r.json();
        var runs = (data && data.runs) || [];
        if (!runs.length) {
          body.innerHTML = "<p class=\"muted\">No Python runs recorded yet.</p>";
          return;
        }
        var rows = runs
          .slice(0, 20)
          .map(function (run) {
            var id = escHtml(run.run_id || "");
            var name = escHtml(run.name || "");
            var st = escHtml(run.state || "");
            var calls = escHtml(run.calls != null ? run.calls : "");
            var secTxt = run.seconds != null ? escHtml(run.seconds + "s") : "-";
            return (
              "<tr><td><code>" + id + "</code></td><td>" + name + "</td><td>" + st +
              "</td><td>" + calls + "</td><td>" + secTxt +
              '</td><td><a href="/api/programs/runs/' + encodeURIComponent(run.run_id) +
              '/view" target="_blank" rel="noopener">View Python &amp; Map</a></td></tr>'
            );
          })
          .join("");
        body.innerHTML =
          '<table style="width:100%;border-collapse:collapse;font-size:0.9rem">' +
          "<thead><tr><th align=\"left\">Run ID</th><th align=\"left\">Name</th><th align=\"left\">State</th>" +
          "<th align=\"left\">Calls</th><th align=\"left\">Time</th><th align=\"left\">Viewer</th></tr></thead>" +
          "<tbody>" + rows + "</tbody></table>";
      } catch (err) {
        body.textContent = "Python runs unavailable (" + err.message + ")";
      }
    }

    document.getElementById("py-runs-refresh").addEventListener("click", refreshRuns);
    refreshRuns();
  }

  function mountRoomPythonInspector() {
    var idInput = document.getElementById("b-id");
    if (!idInput || document.getElementById("b-python-wrap")) return;
    var wrap = document.createElement("div");
    wrap.id = "b-python-wrap";
    wrap.style.marginTop = "10px";
    wrap.innerHTML =
      '<div style="display:flex;justify-content:space-between;align-items:center">' +
      "<label for=\"b-python-code\">Room Python (@room / @transform)</label>" +
      '<button id="b-python-copy" type="button">Copy Python</button></div>' +
      '<pre id="b-python-code" style="max-height:220px;overflow:auto;padding:8px;border-radius:6px;background:#121820;color:#d8e2ec;font-size:12px;white-space:pre-wrap"># Select a room to view its Python definition.</pre>';
    idInput.parentElement.appendChild(wrap);

    var lastId = "";
    var cachedRooms = null;

    async function updateForRoom(roomId) {
      var pre = document.getElementById("b-python-code");
      if (!pre || !roomId) return;
      try {
        var r = await fetch("/api/dungeon-map");
        if (r.ok) {
          var map = await r.json();
          cachedRooms = (map && map.rooms) || [];
        }
        var found = (cachedRooms || []).find(function (rm) {
          return rm.id === roomId;
        });
        pre.textContent = formatRoomAsPython(found || { id: roomId });
      } catch (err) {
        pre.textContent = "# Unable to load room Python: " + err.message;
      }
    }

    document.getElementById("b-python-copy").addEventListener("click", function () {
      var pre = document.getElementById("b-python-code");
      if (pre && navigator.clipboard) {
        navigator.clipboard.writeText(pre.textContent || "");
      }
    });

    setInterval(function () {
      var cur = (idInput.value || "").trim();
      if (cur && cur !== lastId) {
        lastId = cur;
        updateForRoom(cur);
      }
    }, 350);
  }

  function init() {
    mountPythonRunsPanel();
    mountRoomPythonInspector();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
