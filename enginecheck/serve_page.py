"""The single page served by enginecheck serve: plan, goal, run button, live grid."""

PAGE_HTML = """\
<!doctype html>
<html lang=en>
<meta charset=utf-8>
<meta name=viewport content='width=device-width,initial-scale=1'>
<meta name=color-scheme content='light dark'>
<title>enginecheck serve</title>
<style>{{CSS}}</style>
<body>
<h1>enginecheck serve</h1>
<p class=sub>Lemonade {{VERSION}} at <code>{{SERVER}}</code></p>
<div class=card>
<h2>Plan</h2>
<p>{{COUNT}} model and engine pairs to check:</p>
<ul>{{PAIRS}}</ul>
<p id=hint>{{HINT}}</p>
</div>
<div class=card>
<h2>Run</h2>
<label>Goal:
<select id=goal>
<option value=speed{{GOAL_SPEED}}>speed</option>
<option value=capability{{GOAL_CAPABILITY}}>capability</option>
</select>
</label>
<p class=caveat>Nothing is loaded yet. Each pair is loaded, checked and unloaded in turn,
so other models on this server may be unloaded too.</p>
<button id=run>Run checks</button>
<p id=message></p>
</div>
<div class=card>
<h2>Status</h2>
<div id=grid><p>No checks have run yet.</p></div>
</div>
<iframe id=report title=report style='width:100%;height:600px;border:1px solid var(--line);display:none'>
</iframe>
<script>
const token = "{{TOKEN}}";
const statusEl = document.getElementById("grid");
const messageEl = document.getElementById("message");
const reportEl = document.getElementById("report");
let pollInterval;

function htmlEscape(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

function badge(status) {
  // The report's badge classes: s-PASS, s-FAIL, s-ERROR (not measured), s-unsupported.
  const cls = "s-" + String(status).replace(/[^A-Za-z+-]/g, "");
  return "<span class='s " + cls + "'><b>" + htmlEscape(status) + "</b></span>";
}

function render(rows) {
  if (!rows.length) {
    statusEl.innerHTML = "<p>No results yet.</p>";
    return;
  }
  const checks = [];
  const cols = [];
  const seenCheck = new Set();
  const seenCol = new Set();
  const byCheck = {};
  for (const r of rows) {
    if (!seenCheck.has(r.check)) {
      seenCheck.add(r.check);
      checks.push(r.check);
    }
    const col = r.model + " on " + r.target;
    if (!seenCol.has(col)) {
      seenCol.add(col);
      cols.push(col);
    }
    byCheck[r.check] = byCheck[r.check] || {};
    byCheck[r.check][col] = r.status;
  }
  let h = "<div class=wrap><table><thead><tr><th>check</th>";
  for (const c of cols) {
    h += "<th>" + htmlEscape(c) + "</th>";
  }
  h += "</tr></thead><tbody>";
  for (const ch of checks) {
    h += "<tr><td>" + htmlEscape(ch) + "</td>";
    for (const c of cols) {
      const st = byCheck[ch] && byCheck[ch][c] ? byCheck[ch][c] : "-";
      h += "<td>" + (st === "-" ? "-" : badge(st)) + "</td>";
    }
    h += "</tr>";
  }
  h += "</tbody></table></div>";
  statusEl.innerHTML = h;
}

async function poll() {
  const r = await fetch("/status");
  const j = await r.json();
  render(j.rows);
  if (j.error) messageEl.textContent = j.error;
  if (j.done) {
    clearInterval(pollInterval);
    messageEl.textContent = "Done.";
    reportEl.style.display = "block";
    reportEl.src = "/report";
  }
}

document.getElementById("run").addEventListener("click", async () => {
  messageEl.textContent = "Starting...";
  const g = document.getElementById("goal").value;
  const r = await fetch("/run", {
    method: "POST",
    headers: {"X-EngineCheck-Token": token, "X-EngineCheck-Goal": g}
  });
  if (r.status === 403) {
    messageEl.textContent = "Forbidden: invalid token.";
    return;
  }
  if (r.status === 409) {
    messageEl.textContent = "Already running.";
    return;
  }
  if (!r.ok) {
    messageEl.textContent = "Error: " + r.status;
    return;
  }
  poll();
  pollInterval = setInterval(poll, 1000);
});

// A reload during or after a run picks up where it is.
fetch("/status").then(r => r.json()).then(j => {
  if (j.running) {
    poll();
    pollInterval = setInterval(poll, 1000);
  } else if (j.done) {
    poll();
  }
});
</script>
</body>
</html>
"""
