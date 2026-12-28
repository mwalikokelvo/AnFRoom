// Toolbox: functioning tools run via /api/toolbox_run; catalogue labels
// manual / not-built tools honestly instead of presenting them as features.
(function () {
  var root = document.getElementById("toolbox-app");
  if (!root) return;
  function el(tag, text) {
    var e = document.createElement(tag);
    if (text) e.textContent = text;
    return e;
  }
  function lab(id, text) {
    var l = el("label", text); l.htmlFor = id; return l;
  }
  var search = el("input"); search.type = "search"; search.id = "tb-search";
  search.placeholder = "Search 92 tools…";
  var searchLabel = lab("tb-search", "Search tools");
  var select = el("select"); select.id = "tb-tool";
  var selectLabel = lab("tb-tool", "Functioning tool");
  var input = el("textarea"); input.rows = 4; input.id = "tb-input";
  input.placeholder = "Input (text, colour #336699, expression, subtitle…)";
  var inputLabel = lab("tb-input", "Tool input");
  var extra = el("input"); extra.type = "text"; extra.id = "tb-extra";
  extra.placeholder = 'Extra options as JSON, e.g. {"fg":"#000","bg":"#fff"}';
  var extraLabel = lab("tb-extra", "Extra options JSON");
  var runBtn = el("button", "Run tool"); runBtn.type = "button";
  var copyBtn = el("button", "Copy result"); copyBtn.type = "button";
  copyBtn.className = "secondary";
  var file = el("input"); file.type = "file"; file.id = "tb-file";
  var fileLabel = lab("tb-file", "Load a file as base64 input");
  var dlBtn = el("button", "Download result file"); dlBtn.type = "button";
  dlBtn.className = "secondary";
  var recVoice = el("button", "Record voice"); recVoice.type = "button";
  recVoice.className = "secondary";
  var recScreen = el("button", "Record screen"); recScreen.type = "button";
  recScreen.className = "secondary";
  var subBtn = el("button", "Auto subtitle (speak)"); subBtn.type = "button";
  subBtn.className = "secondary";
  var lastResult = null;
  var out = el("pre"); out.setAttribute("aria-live", "polite");
  out.textContent = "Sign in, pick a functioning tool, run it — result appears here.";
  var list = el("ul"); list.className = "meta";
  var tools = [];
  function renderList() {
    var q = search.value.toLowerCase();
    list.textContent = "";
    tools.filter(function (t) {
      return !q || (t.name + " " + t.category + " " + t.status).toLowerCase().indexOf(q) >= 0;
    }).forEach(function (t) {
      list.appendChild(el("li",
        t.name + " (" + t.category + ") — " + t.status + ": " + t.note));
    });
  }
  function api(method, args) {
    var token = localStorage.getItem("kevoroom-owner-token") || "";
    if (!token) return Promise.reject(new Error("Enter your owner token first."));
    return fetch("/api/" + method, {
      method: "POST",
      headers: {"Content-Type": "application/json",
                "Authorization": "Bearer " + token},
      body: JSON.stringify({args: args || {}})
    }).then(function (r) {
      return r.json().then(function (j) {
        if (!r.ok) throw new Error(j.error || ("HTTP " + r.status));
        return j.result !== undefined ? j.result : j;
      });
    });
  }
  function load() {
    api("toolbox_catalog", {}).then(function (cat) {
      tools = cat.tools;
      select.textContent = "";
      tools.filter(function (t) { return t.status === "functioning"; })
        .forEach(function (t) {
          var o = el("option", t.name + " — " + t.category);
          o.value = t.slug; select.appendChild(o);
        });
      out.textContent = cat.total + " tools catalogued: " +
        cat.counts.functioning + " functioning, " + cat.counts.manual +
        " manual/planner only, " + cat.counts.not_built +
        " not built (labelled, not features).";
      renderList();
    }).catch(function (e) { out.textContent = e.message; });
  }
  runBtn.addEventListener("click", function () {
    var args = {input: input.value};
    if (extra.value.trim()) {
      try { Object.assign(args, JSON.parse(extra.value)); }
      catch (e) { out.textContent = "Extra options must be valid JSON."; return; }
    }
    api("toolbox_run", {tool: select.value, args: args})
      .then(function (r) { lastResult = r;
        out.textContent = JSON.stringify(r, null, 2); })
      .catch(function (e) { out.textContent = "Error: " + e.message; });
  });
  copyBtn.addEventListener("click", function () {
    if (navigator.clipboard) navigator.clipboard.writeText(out.textContent);
  });
  search.addEventListener("input", renderList);
  file.addEventListener("change", function () {
    var f = file.files[0]; if (!f) return;
    if (f.size > 700000) { out.textContent =
      "File too large for the toolbox (max 700 KB)."; return; }
    var reader = new FileReader();
    reader.onload = function () {
      input.value = String(reader.result).split(",", 2)[1] || "";
      out.textContent = f.name + " loaded (" + f.size +
        " bytes) as base64. Pick the tool, add options, Run.";
    };
    reader.readAsDataURL(f);
  });
  dlBtn.addEventListener("click", function () {
    var r = lastResult && lastResult.result;
    if (!r) { out.textContent = "Run a tool first."; return; }
    var blob = null, name = "toolbox-result";
    if (r.data_b64) {
      var bin = atob(r.data_b64), bytes = new Uint8Array(bin.length);
      for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      blob = new Blob([bytes]); name += "." + (r.format || "bin");
    } else if (r.svg) { blob = new Blob([r.svg], {type: "image/svg+xml"});
      name += ".svg"; }
    else if (r.srt) { blob = new Blob([r.srt], {type: "text/plain"});
      name += ".srt"; }
    if (!blob) { out.textContent = "This result has no file to download.";
      return; }
    var a = el("a"); a.href = URL.createObjectURL(blob); a.download = name;
    a.click(); setTimeout(function () { URL.revokeObjectURL(a.href); }, 4000);
  });
  function record(kind, btn) {
    if (btn.dataset.recording) { btn._rec.stop(); return; }
    var get = kind === "screen"
      ? navigator.mediaDevices.getDisplayMedia({video: true, audio: true})
      : navigator.mediaDevices.getUserMedia({audio: true});
    get.then(function (stream) {
      var rec = new MediaRecorder(stream), chunks = [];
      btn._rec = rec; btn.dataset.recording = "1";
      btn.textContent = "Stop recording";
      rec.ondataavailable = function (e) { chunks.push(e.data); };
      rec.onstop = function () {
        delete btn.dataset.recording;
        btn.textContent = kind === "screen" ? "Record screen" : "Record voice";
        stream.getTracks().forEach(function (t) { t.stop(); });
        var blob = new Blob(chunks, {type: rec.mimeType || "video/webm"});
        var reader = new FileReader();
        reader.onload = function () {
          input.value = String(reader.result).split(",", 2)[1] || "";
          select.value = kind === "screen" ? "screen_recorder"
                                           : "voice_recorder";
          out.textContent = "Recorded " + blob.size + " bytes (" +
            blob.type + "). Press Run tool to validate it in the room.";
        };
        reader.readAsDataURL(blob);
      };
      rec.start();
    }).catch(function (e) { out.textContent =
      "Recording not available here: " + e.message; });
  }
  recVoice.addEventListener("click", function () { record("voice", recVoice); });
  recScreen.addEventListener("click", function () { record("screen", recScreen); });
  var recog = null;
  subBtn.addEventListener("click", function () {
    if (recog) { recog.stop(); return; }
    var SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) { out.textContent = "This browser has no speech recogniser, " +
      "so Auto Subtitle cannot transcribe here (nothing is faked)."; return; }
    recog = new SR(); recog.continuous = true; recog.interimResults = false;
    var t0 = Date.now(), segments = [], last = 0;
    subBtn.textContent = "Stop auto subtitle";
    recog.onresult = function (e) {
      for (var i = e.resultIndex; i < e.results.length; i++) {
        if (!e.results[i].isFinal) continue;
        var now = (Date.now() - t0) / 1000;
        segments.push({start: Math.round(last * 100) / 100,
                       end: Math.round(now * 100) / 100,
                       text: e.results[i][0].transcript.trim()});
        last = now;
      }
    };
    recog.onend = function () {
      recog = null; subBtn.textContent = "Auto subtitle (speak)";
      if (!segments.length) { out.textContent = "No speech captured."; return; }
      select.value = "auto_subtitle";
      extra.value = JSON.stringify({segments: segments});
      out.textContent = segments.length +
        " speech segment(s) captured. Press Run tool for SRT/VTT.";
    };
    recog.onerror = function (e) { out.textContent =
      "Speech recogniser error: " + e.error; };
    recog.start();
  });
  [searchLabel, search, selectLabel, select, inputLabel, input,
   extraLabel, extra, runBtn, copyBtn, fileLabel, file, dlBtn,
   recVoice, recScreen, subBtn, out, list]
    .forEach(function (e) { root.appendChild(e); });
  load();
  document.addEventListener("kevoroom-signed-in", load);
  document.addEventListener("kevoroom-signed-out", function () {
    tools = []; select.textContent = ""; list.textContent = "";
    out.textContent = "Sign in, pick a functioning tool, run it — result appears here.";
  });
})();
