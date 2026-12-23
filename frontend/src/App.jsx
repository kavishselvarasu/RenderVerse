import Training from "./Training";
import Dashboard from "./Dashboard";
import PerformanceReport from "./PerformanceReport";
import RenderProgress from "./RenderProgress";
import { Field, Help, Icon } from "./Controls";
import { useState, useRef } from 'react';

// Generate cryptographically strong random tokens instead of Math.random()
function generateSecureId(length = 16) {
  if (window.crypto && window.crypto.getRandomValues) {
    const array = new Uint8Array(length);
    window.crypto.getRandomValues(array);
    return Array.from(array, (b) => b.toString(16).padStart(2, "0")).join("").slice(0, length);
  }
  throw new Error("Secure browser randomness is required.");
}

function startTimer() {
  const start = performance.now();
  return () => (performance.now() - start) / 1000;
}

export default function App() {
  const [isDragging, setIsDragging] = useState(false);
  const [isRendering, setIsRendering] = useState(false);
  const [renderResult, setRenderResult] = useState(null);
  const [error, setError] = useState(null);
  const [monitor, setMonitor] = useState(null);
  const [progress, setProgress] = useState("");

  const [selectedFile, setSelectedFile] = useState(null);

  const [cameraMode, setCameraMode] = useState("scene");
  const [sceneInfo, setSceneInfo] = useState(null);
  const [checking, setChecking] = useState(false);
  const needsCamera = sceneInfo && !sceneInfo.camera && cameraMode === "scene";
  const [scenePath, setScenePath] = useState("");
  const [keyError, setKeyError] = useState("");
  const keyRef = useRef(null);
  const [apiKey, setApiKey] = useState("");
  const [saved, setSaved] = useState([]);
  const [historyMessage, setHistoryMessage] = useState("");

  // Settings State
  const [engine, setEngine] = useState("CYCLES");
  const [fps, setFps] = useState(24);
  const [standardSamples, setSamples] = useState(64);
  const [preview, setPreview] = useState(false);
  const samples = preview ? Math.min(Number(standardSamples) || 8, 8) : standardSamples;
  const keyVersion = useRef(0);
  const [startFrame, setStartFrame] = useState(1);
  const [endFrame, setEndFrame] = useState(1);

  const [outputFormat, setOutputFormat] = useState("");

  // History State
  const [history, setHistory] = useState([]);
  const [training, setTraining] = useState(false);
  const [activeTab, setActiveTab] = useState('upload');

  // Refs for file input and active job cancellation
  const browseRef = useRef(null);
  const fileInputRef = useRef(null);
  const currentClientIdRef = useRef(null);
  const currentCancelTokenRef = useRef(null);

  const getBackendUrls = () => {
    const backendHost = import.meta.env.VITE_BACKEND_HOST || window.location.hostname || "localhost";
    const backendPort = import.meta.env.VITE_BACKEND_PORT || "8000";
    const isSecure = window.location.protocol === "https:";
    const httpProto = isSecure ? "https" : "http";
    const wsProto = isSecure ? "wss" : "ws";
    return {
      httpBase: `${httpProto}://${backendHost}:${backendPort}`,
      wsBase: `${wsProto}://${backendHost}:${backendPort}`
    };
  };

  const loadSaved = async () => {
    const version = keyVersion.current;
    setHistoryMessage("Loading saved renders…");
    try {
      const response = await fetch(getBackendUrls().httpBase + "/results", {
        headers: { "X-API-Key": apiKey },
      });
      if (!response.ok) throw new Error("Saved renders require an individual worker key.");
      const results = await response.json();
      if (keyVersion.current !== version) return;
      setSaved(results);
      setHistoryMessage(results.length ? "" : "No saved renders for this key.");
    } catch (err) {
      if (keyVersion.current !== version) return;
      setSaved([]);
      setHistoryMessage(err.message);
    }
  };

  const downloadSaved = async (item) => {
    const version = keyVersion.current;
    try {
      const response = await fetch(getBackendUrls().httpBase + "/results/" + item.id, {
        headers: { "X-API-Key": apiKey },
      });
      if (!response.ok) throw new Error("This file has expired or is unavailable.");
      const blob = await response.blob();
      if (keyVersion.current !== version) return;
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = `render_${item.id}.${item.format.toLowerCase()}`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    } catch (err) {
      setHistoryMessage(err.message);
    }
  };

  const handleDragOver = (e) => {
    e.preventDefault();
    setIsDragging(true);
  };

  const handleDragLeave = (e) => {
    e.preventDefault();
    setIsDragging(false);
  };

  const handleDrop = (e) => {
    e.preventDefault();
    setIsDragging(false);
    setError(null);
    setRenderResult(null);

    if (isRendering) return;
    const file = e.dataTransfer.files[0];
    validateAndSetFile(file);
  };

  const handleFileSelect = (e) => {
    setError(null);
    setRenderResult(null);

    const file = e.target.files[0];
    validateAndSetFile(file);

    e.target.value = null;
  };

  const validateAndSetFile = (file) => {
    if (!file || isRendering) return;
    const lowerName = file.name.toLowerCase();
    if (!lowerName.endsWith('.blend') && !lowerName.endsWith('.zip')) {
      setError("Invalid file type. Please upload a .blend or .zip file.");
      return;
    }
    const maxBytes = 500 * 1024 * 1024; // 500 MB client-side guard
    if (file.size > maxBytes) {
      setError("File exceeds the 500 MB maximum size limit.");
      return;
    }
    setSceneInfo(null);
    setCameraMode("scene");
    setOutputFormat("");
    setProgress("");
    setStartFrame(1);
    setEndFrame("");
    setScenePath("");
    setPreview(false);
    setSelectedFile(file);
  };

  const still = outputFormat === "PNG";
  const first = Number(startFrame);
  const last = still ? first : Number(endFrame);
  const count = last - first + 1;
  const validFrame = n => Number.isInteger(n) && n >= 1 && n <= 1048574;
  function validationMessage() {
    if (!selectedFile) return "Upload a Blender project to begin.";
    if (!outputFormat) return "Choose PNG, MP4 or ZIP to continue.";
    if (needsCamera) return "Camera missing. Select Auto Camera, Turntable or change the file.";
    if (still && cameraMode === "turntable") return "Choose a fixed camera for PNG or switch to MP4 or ZIP.";
    if (!still && endFrame === "") return "Enter an end frame or use the checked scene range.";
    if (!validFrame(first) || !validFrame(last)) return "Frame numbers must be whole numbers from 1 to 1,048,574.";
    if (!still && count < 2) return "End frame must be higher than start frame. Choose PNG for one frame.";
    if (count > 1000) return "Choose a range of up to 1,000 frames.";
    if (!Number.isInteger(Number(samples)) || samples < 1 || samples > 1024) return "Enter a whole sample count from 1 to 1,024.";
    return "";
  }
  const issue = validationMessage();
  const range = still ? String(first) : [first, last].join(" – ");
  const canUseScene = sceneInfo && sceneInfo.first > 0 && sceneInfo.last > sceneInfo.first && sceneInfo.last - sceneInfo.first < 1000;
  function changeFile() {
    setSelectedFile(null);
    setSceneInfo(null);
    setOutputFormat("");
    setProgress("");
    setError(null);
    setRenderResult(null);
  }

  function newProject() {
    changeFile();
    setMonitor(null);
    setScenePath("");
    setCameraMode("scene");
    setStartFrame(1);
    setEndFrame("");
    setEngine("CYCLES");
    setFps(24);
    setSamples(64);
    setPreview(false);
    browseRef.current?.focus();
    browseRef.current?.scrollIntoView({ block: "center" });
  }

  const handleCancelRender = async (e) => {
    if (e) e.stopPropagation();
    const clientId = currentClientIdRef.current;
    const cancelToken = currentCancelTokenRef.current;
    const { httpBase } = getBackendUrls();

    setProgress("Cancelling job and releasing GPU for next queued task...");

    if (clientId) {
      try {
        const headers = {};
        if (cancelToken) headers["X-Cancel-Token"] = cancelToken;
        if (apiKey) headers["X-API-Key"] = apiKey;

        const response = await fetch(`${httpBase}/cancel/${clientId}`, {
          method: "POST",
          headers
        });
        if (!response.ok) throw new Error("Cancellation was not confirmed. Check the job and retry.");
      } catch (err) {
        setError(err.message || "Unable to confirm cancellation.");
      }
    }

  };

  function promptForKey() {
    setActiveTab("upload");
    setProgress("Worker access required. Your project is still selected.");
    setKeyError(apiKey
      ? "This worker rejected the key. Enter the key configured when the server started, then retry."
      : "This worker requires a key. Enter the key configured when the server started, then retry.");
    requestAnimationFrame(() => {
      const input = keyRef.current;
      if (!input) return;
      input.closest("details").open = true;
      input.focus();
      input.scrollIntoView({ block: "center" });
    });
  }

  const sendToProviderNode = async (file, inspect = false) => {
    if (isRendering || (!inspect && issue)) return;
    if (!window.crypto?.getRandomValues) {
      setError("Open RenderVerse in a browser with secure randomness.");
      return;
    }
    setMonitor(null);
    const elapsedSeconds = startTimer();
    setChecking(inspect);
    setIsRendering(true);
    setKeyError("");
    setProgress("Checking worker access…");
    setError(null);
    setRenderResult(null);

    const { httpBase, wsBase } = getBackendUrls();
    const clientId = generateSecureId(16);
    const cancelToken = generateSecureId(32);

    currentClientIdRef.current = clientId;
    currentCancelTokenRef.current = cancelToken;


    let ws = null;
    let sampleLimit = "";
    let lastSample = "";
    const readings = [];

    try {
      const access = await fetch(httpBase + "/worker/access", {
        headers: apiKey ? { "X-API-Key": apiKey } : {},
        cache: "no-store",
        signal: AbortSignal.timeout(10000),
      });
      if (access.status === 401) {
        promptForKey();
        return;
      }
      if (!access.ok) throw new Error("Could not check worker access. Check the server and retry.");
      setProgress("Connecting to GPU node...");
      ws = new WebSocket(`${wsBase}/ws/${clientId}`);

      ws.onmessage = (event) => {
        if (currentClientIdRef.current !== clientId) return;
        if (event.data.startsWith("RV_STATUS ")) {
          const status = JSON.parse(event.data.slice(10));
          if (status.poll || status.written) readings.push(status);
          setMonitor(status);
          return;
        }
        const limit = event.data.match(/^DEVICE_LOG: Cycles sample limit (\d+)$/);
        if (limit) sampleLimit = limit[1];
        const sample = event.data.match(/\bSample\s+(\d+\s*\/\s*\d+)/i);
        if (sample) lastSample = sample[1];
        setProgress(event.data);
      };

      ws.onclose = () => {
        if (currentClientIdRef.current === clientId) {
          setMonitor(null);
          setProgress("Live updates disconnected. Waiting for the worker response…");
        }
      };
      ws.onerror = () => {
        console.warn("WebSocket stream warning: real-time logs may be delayed.");
      };

      await new Promise((resolve) => {
        const timer = setTimeout(resolve, 500);
        ws.onopen = () => {
          ws.send(cancelToken);
          clearTimeout(timer);
          resolve();
        };
      });

      const formData = new FormData();
      formData.append("file", file);
      if (!inspect && outputFormat === "MP4") formData.append("fps", fps);
      formData.append("camera_mode", cameraMode);
      formData.append("inspect_only", String(inspect));
      if (scenePath) formData.append("scene_path", scenePath);
      formData.append("client_id", clientId);
      formData.append("engine", engine);
      formData.append("preview", String(preview && !inspect));
      formData.append("samples", Math.min(Math.max(Number(samples) || 64, 1), 1024));
      formData.append("start_frame", inspect ? 1 : first);
      formData.append("end_frame", inspect ? 1 : last);
      // The worker returns PNG for equal frame numbers and accepts ZIP or MP4 for sequences.
      formData.append("output_format", !inspect && outputFormat === "MP4" ? "MP4" : "ZIP");

      const headers = {
        "X-Cancel-Token": cancelToken
      };
      if (apiKey) {
        headers["X-API-Key"] = apiKey;
      }

      const response = await fetch(`${httpBase}/render`, {
        method: "POST",
        headers,
        body: formData,
      });

      if (response.status === 401) {
        promptForKey();
        return;
      }
      const contentType = response.headers.get("content-type") || "";

      if (contentType.includes("application/json")) {
        if (inspect && response.ok) {
          setSceneInfo(await response.json());
          setProgress("Scene checked. Review the camera and frame range.");
          return;
        }
        const errorData = await response.json();
        const msg =
          (typeof errorData.detail === "string" ? errorData.detail : null) ||
          errorData.details ||
          errorData.error ||
          "Render failed in the container.";
        if (response.status === 499) {
          setProgress("Job cancelled.");
          setError(null);
          return;
        }
        throw new Error(msg);
      }

      if (!response.ok) {
        throw new Error(`The provider node returned error status ${response.status}.`);
      }

      const fileBlob = await response.blob();
      const elapsed = elapsedSeconds();
      const fileUrl = URL.createObjectURL(fileBlob);

      let actualFormat = outputFormat;
      if (contentType.includes("image/png")) {
        actualFormat = "PNG";
      } else if (contentType.includes("video/mp4")) {
        actualFormat = "MP4";
      } else {
        actualFormat = "ZIP";
      }


      const retained = response.headers.get("X-Artifact-Saved") === "true";
      setProgress(retained ? "Render complete. Saved to worker history." : "Render complete. Download available in this tab.");

      const a = document.createElement("a");
      a.href = fileUrl;
      a.download = `render_verse_output.${actualFormat.toLowerCase()}`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);

      const newHistoryItem = {
        id: clientId,
        elapsed,
        timings: JSON.parse(response.headers.get("X-Render-Times") || "null"),
        benchmark: { preview, readings, engine, samples: Number(samples), first, last, fps: actualFormat === "MP4" ? fps : null },
        filename: file.name,
        url: fileUrl,
        format: actualFormat,
        details: [
          preview ? "Fast preview" : "Standard", elapsed.toFixed(2) + " s total",
          engine === "CYCLES" ? "Cycles" : "Eevee", cameras[cameraMode],
          sampleLimit === String(samples) ? "Cycles sample limit " + sampleLimit : samples + " samples requested",
          sampleLimit && sampleLimit !== String(samples) && "Blender limit " + sampleLimit,
          still ? "Frame " + first : count + " frames (" + range + ")",
          actualFormat === "MP4" && videoTiming,
          lastSample && "Last sample log " + lastSample,
        ].filter(Boolean).join(" · "),
        timestamp: new Date().toLocaleString()
      };
      setRenderResult(newHistoryItem);
      setHistory((prev) => [newHistoryItem, ...prev]);
      setSelectedFile(null);
      setOutputFormat("");

    } catch (err) {
      setProgress("");
      setError(err.message || "Failed to communicate with provider node.");
    } finally {
      setChecking(false);
      setIsRendering(false);
      currentClientIdRef.current = null;
      currentCancelTokenRef.current = null;
      if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
        ws.close();
      }
    }
  };

  const cameras = { scene: "Scene camera", auto: "Auto Camera", turntable: "360° Turntable" };
  const videoTiming = fps + " fps · " + (count / fps).toFixed(2) + " s";
  const formats = { PNG: "Single image", MP4: "Video · " + fps + " fps", ZIP: "PNG sequence" };
  const summary = [
    ["Project", selectedFile?.name || "No file selected"],
    ["Format", outputFormat || "Choose a format"],
    ["Engine", engine === "CYCLES" ? "Cycles" : "Eevee"],
    ["Camera", cameras[cameraMode]],
    ["Mode", preview ? "Fast preview" : "Standard"],
    ["Samples", samples || "—"],
    [still ? "Frame" : "Frames", outputFormat && validFrame(first) && validFrame(last) && count > 0 ? range : "—"],
  ];
  if (outputFormat === "MP4" && count >= 2 && validFrame(first) && validFrame(last)) {
    summary.push(["Playback", videoTiming]);
  }

  const changeKey = e => {
    setKeyError("");
    keyVersion.current++;
    setApiKey(e.target.value.trim());
    setSaved([]);
    setHistoryMessage("");
    history.forEach(item => URL.revokeObjectURL(item.url));
    setHistory([]);
    setRenderResult(null);
  };

  return <>
    <header><div className="bar">
      <strong className="brand"><Icon name="cube" />RenderVerse</strong>
      <nav>
        <button disabled={training} aria-pressed={activeTab === "upload"} onClick={() => setActiveTab("upload")}>New render</button>
        <button disabled={training} aria-pressed={activeTab === "history"} onClick={() => setActiveTab("history")}>Dashboard ({history.length})</button>
        <button disabled={isRendering} aria-pressed={activeTab === "train"} onClick={() => setActiveTab("train")}>Train</button>
      </nav>
    </div></header>
    <main>
      {activeTab === "train" ? <Training apiKey={apiKey} onKey={changeKey} urls={getBackendUrls()}
        busy={training} setBusy={setTraining} generateId={generateSecureId} /> : activeTab === "upload" ? <>
        <h1>New render</h1>
        <div className="workspace">
          <div className="config">
            <section>
              <h2>Project <Help name="Project">Choose a trusted .blend file or ZIP with its linked assets. Pack textures or use relative paths. The upload limit is 500 MiB.</Help></h2>
              <input hidden type="file" ref={fileInputRef} onChange={handleFileSelect} accept=".blend,.zip" />
              {!selectedFile ? <button ref={browseRef} className={'drop ' + (isDragging ? 'dragging' : '')}
                onDragOver={handleDragOver} onDragLeave={handleDragLeave} onDrop={handleDrop}
                onClick={() => fileInputRef.current.click()}>
                <Icon name="upload" /><strong>Drop your file here or <span>browse</span></strong>
                <small>.blend or .zip · Up to 500 MiB</small>
              </button> : <>
                <div className="file"><Icon name="cube" /><div><strong>{selectedFile.name}</strong>
                  <small>{(selectedFile.size / 1048576).toFixed(2)} MiB</small></div>
                  <button onClick={changeFile} disabled={isRendering}>Change file</button>
                </div>
                {selectedFile.name.toLowerCase().endsWith(".zip") &&
                  <Field label="Main scene path" tip="Required when the ZIP includes more than one .blend. Enter the exact path inside the archive.">
                    <input id="path" disabled={isRendering} value={scenePath} placeholder="project/main.blend"
                      onChange={e => { setScenePath(e.target.value); setSceneInfo(null); }} />
                  </Field>}
                <div className="actions">
                  <button disabled={isRendering} onClick={() => sendToProviderNode(selectedFile, true)}>Check scene</button>
                  <Help name="Check scene">Inspect the camera, frame range and external assets before rendering. This uploads your file separately.</Help>
                </div>
                {sceneInfo && <div className="report" role="status">
                  <strong>Blender {sceneInfo.version} · {sceneInfo.width} × {sceneInfo.height}</strong>
                  <div>Camera: {sceneInfo.camera || "Missing"} · Saved engine: {sceneInfo.engine}</div>
                  <div>{sceneInfo.animation ? "Animation data found" : "No animation data detected"} · Frames {sceneInfo.first}–{sceneInfo.last}</div>
                  <small>{sceneInfo.vertices.toLocaleString()} base vertices · {sceneInfo.missing} unresolved assets · {(sceneInfo.width * sceneInfo.height * 4 / 1048576).toFixed(1)} MiB per raw RGBA frame</small>
                  {sceneInfo.warnings.map(w => <p key={w}>{w}</p>)}
                </div>}
              </>}
            </section>
            <section>
              <h2>Output format <Help name="Output format">PNG renders one still. MP4 combines the selected frames into one video. ZIP keeps every frame as a separate PNG for editing.</Help></h2>
              <div className="formats" role="radiogroup" aria-label="Output format" aria-required="true">
                {Object.entries(formats).map(([format, description]) =>
                  <label key={format}>
                    <input type="radio" name="format" value={format} required disabled={!selectedFile || isRendering} checked={outputFormat === format}
                      onChange={() => { setOutputFormat(format); setError(null); }} />
                    <Icon name={format} /><strong>{format}</strong><small>{description}</small>
                  </label>)}
              </div>
              {outputFormat && <>
                <div className="fields">
                  <Field label={still ? "Frame" : "Start frame"} tip="The first frame to render, starting at 1. For a PNG this is the only frame.">
                    <input id="start" type="number" min="1" disabled={isRendering} value={startFrame} onChange={e => setStartFrame(e.target.value)} />
                  </Field>
                  {!still && <Field label="End frame" tip="This frame is included. Select 2–1,000 frames. At 24 fps, 48 frames give two seconds of video.">
                    <input id="end" type="number" min={first + 1} placeholder="Last frame" disabled={isRendering} value={endFrame} onChange={e => setEndFrame(e.target.value)} />
                  </Field>}
                </div>
                {outputFormat === "MP4" && <Field label="Playback speed" tip="24 fps is the default. Lower rates play the same frames more slowly. For smoother motion, render more animated frames.">
                  <select id="fps" disabled={isRendering} value={fps} onChange={e => setFps(Number(e.target.value))}>
                    {[8, 12, 15, 24, 25, 30, 48, 50, 60].map(rate => <option key={rate} value={rate}>{rate} fps</option>)}
                  </select>
                </Field>}
                {canUseScene && !still && <button disabled={isRendering} onClick={() => { setStartFrame(sceneInfo.first); setEndFrame(sceneInfo.last); }}>Use scene frames ({sceneInfo.first}–{sceneInfo.last})</button>}
                {sceneInfo && validFrame(last) && (first < sceneInfo.first || last > sceneInfo.last) && <p>Selected frames extend outside the saved range.</p>}
              </>}
            </section>
            <section>
              <h2>Render settings</h2>
              <Field label="Render mode" tip="Fast preview keeps the frame range and playback speed. Smaller frames and fewer samples can look softer or noisier. Switch back to Standard for final output.">
                <select id="mode" value={preview ? "preview" : "standard"} disabled={isRendering} onChange={e => setPreview(e.target.value === "preview")}>
                  <option value="standard">Standard · scene resolution</option>
                  <option value="preview">Fast preview · half dimensions, up to 8 samples</option>
                </select>
              </Field>
              {preview && <small>Preview quality · half width and height, up to 8 samples. Standard restores your settings.</small>}
              <div className="fields">
                <Field label="Render engine" tip="Cycles uses ray tracing for realistic lighting. Eevee is faster for previews and needs compatible graphics support on the worker.">
                  <select id="engine" value={engine} onChange={e => setEngine(e.target.value)} disabled={isRendering}>
                    <option value="CYCLES">Cycles</option><option value="BLENDER_EEVEE">Eevee</option>
                  </select>
                </Field>
                <Field label="Samples" tip="RenderVerse defaults to 64 samples per pixel in Cycles. Higher values reduce noise and take longer. Adaptive sampling can stop early. Frame range and playback speed control video length.">
                  <input id="samples" type="number" min="1" max="1024" value={samples} disabled={isRendering || preview} onChange={e => setSamples(e.target.value)} />
                </Field>
              </div>
              <Field label="Camera" tip="Scene camera keeps the original shot. Auto Camera frames the subject. Turntable orbits once over the selected sequence.">
                <select id="camera" value={cameraMode} disabled={isRendering} onChange={e => setCameraMode(e.target.value)}>
                  {Object.entries(cameras).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
              </Field>
              {cameraMode !== "scene" && <small>Generated cameras prioritize rigged models and preserve the original file.</small>}
            </section>
            <details><summary>Private worker access</summary>
              <Field label="Worker key" tip="Required whenever the worker has keys configured. Enter your individual key to retrieve saved renders from Dashboard. The browser keeps it in memory and sends it to the worker for access.">
                <input ref={keyRef} id="key" aria-invalid={!!keyError} aria-describedby={keyError ? "key-error" : undefined} type="password" autoComplete="off" disabled={isRendering} value={apiKey} onChange={changeKey} />
              </Field>
              {keyError && <p className="error" role="alert" id="key-error">{keyError}</p>}
              <small>Leave blank only if the worker has no keys configured. Reloading clears this field. Individual keys enable saved history.</small>
            </details>
          </div>
          <aside>
            {renderResult && <section className="result">
              <h2>Render complete</h2>
              <p>{renderResult.filename}<small>{renderResult.details}</small></p>
              {renderResult.format === "PNG" && <img src={renderResult.url} alt="Rendered frame" />}
              {renderResult.format === "MP4" && <video controls src={renderResult.url} />}
              <a className="primary" href={renderResult.url} download={'render_verse_output.' + renderResult.format.toLowerCase()}>Download {renderResult.format}</a>
              <PerformanceReport item={renderResult} />
              <button onClick={newProject}>Render another project</button>
              <small>Find this download in Dashboard while the tab stays open.</small>
            </section>}
            {isRendering && !checking && monitor && <RenderProgress status={monitor} />}
            <section>
              {(!isRendering || !monitor) && <>
              <h2>{renderResult ? "Next render" : "Render summary"}</h2>
              <dl>{summary.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
              </>}
              {isRendering ? <button className="cancel" onClick={handleCancelRender}>{checking ? "Cancel check" : "Cancel render"}</button> :
                <>
                  <p role="status">{issue || "Ready to render."}</p>
                  <button className="primary" disabled={!!issue} onClick={() => sendToProviderNode(selectedFile)}>
                    {outputFormat ? "Render " + outputFormat : "Start render"}
                  </button>
                </>}
              {error && <p className="error" role="alert">{error}</p>}
            </section>
            <div className="terminal"><strong>{checking ? "Scene check" : "Live terminal"}</strong><p role="status">{progress || "Waiting for a job…"}</p></div>
          </aside>
        </div>
      </> : <>
        <h1>Render dashboard</h1>
        <Dashboard history={history} />
        {apiKey && <section><h2>Saved on worker</h2>
          <button onClick={loadSaved} disabled={historyMessage === "Loading saved renders…"}>Load saved renders</button>
          <p role="status">{historyMessage}</p>
          {saved.map(item => <div className="file" key={item.id}><div>{item.filename}<small>Expires {new Date(item.expires * 1000).toLocaleString()}</small></div>
            <button onClick={() => downloadSaved(item)}>Download {item.format}</button></div>)}
        </section>}
        <section><h2>This tab</h2>{!history.length && <p>No renders yet.</p>}
          {history.map(item => <div key={item.id}><div className="file"><Icon name={item.format} /><div>{item.filename}<small>{item.timestamp}</small><small>{item.details}</small></div>
            <a href={item.url} download={'render_' + item.filename + '.' + item.format.toLowerCase()}>Download {item.format}</a></div><PerformanceReport item={item} /></div>)}
        </section>
      </>}
    </main>
  </>;
}
