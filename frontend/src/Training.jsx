import { useEffect, useRef, useState } from "react";

export default function Training({ urls, apiKey, onKey, busy, setBusy, generateId }) {
  const [epochs, setEpochs] = useState(5);
  const [metrics, setMetrics] = useState([]);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [url, setUrl] = useState("");
  const [gpu, setGpu] = useState(null);
  const job = useRef(null);
  useEffect(() => () => { if (url) URL.revokeObjectURL(url); }, [url]);

  async function cancel() {
    const current = job.current;
    if (!current) return;
    try {
      const response = await fetch(urls.httpBase + "/cancel/" + current.id, {
        method: "POST", headers: current.headers,
      });
      if (job.current === current) {
        setStatus(response.ok ? "Stopping training…" : "Cancellation not confirmed. Retry if still active.");
      }
    } catch {
      setError("Could not reach the worker to cancel.");
    }
  }

  async function train() {
    if (busy) return;
    setBusy(true);
    setMetrics([]);
    setGpu(null);
    setError("");
    setUrl("");
    setStatus("Connecting to worker…");
    let socket;
    try {
      const id = generateId();
      const token = generateId(32);
      const headers = { "X-Cancel-Token": token };
      if (apiKey) headers["X-API-Key"] = apiKey;
      job.current = { id, headers };
      socket = new WebSocket(urls.wsBase + "/ws/" + id);
      socket.onmessage = ({ data }) => {
        if (job.current?.id !== id) return;
        if (data.startsWith("RV_EPOCH ")) {
          const row = JSON.parse(data.slice(9));
          setMetrics(prev => [...prev, row]);
          setStatus(row.epoch === epochs ? "Verifying saved model…" : "Training…");
        } else if (data.startsWith("RV_STATUS ")) {
          setGpu(JSON.parse(data.slice(10)).gpus?.[0]);
        } else setStatus(data);
      };
      await new Promise((resolve, reject) => {
        const timer = setTimeout(() => reject(new Error("Worker connection timed out.")), 10000);
        socket.onopen = () => { clearTimeout(timer); socket.send(token); resolve(); };
        socket.onerror = () => { clearTimeout(timer); reject(new Error("Worker connection failed.")); };
      });
      const response = await fetch(urls.httpBase + "/train?client_id=" + id + "&epochs=" + epochs,
        { method: "POST", headers });
      if (response.status === 499) { setStatus("Training cancelled."); return; }
      if (response.status === 401) throw new Error("Enter the configured worker key and retry.");
      if (!response.ok) {
        const problem = await response.json().catch(() => ({}));
        throw new Error(problem.detail || problem.error || "Training failed.");
      }
      setUrl(URL.createObjectURL(await response.blob()));
      setStatus("Training complete. Download before leaving this tab.");
    } catch (err) {
      setStatus("");
      setError(err.message);
    } finally {
      job.current = null;
      socket?.close();
      setBusy(false);
    }
  }

  return <>
    <h1>Train a model</h1>
    <div className="workspace">
      <div className="config">
        <section>
          <h2>Handwritten digits · PyTorch</h2>
          <p>Train a classifier to recognize digits 0–9 from 8 × 8 images. The worker uses 1,400 training examples and 397 validation examples from the built-in scikit-learn dataset.</p>
          <label>Epochs
            <select value={epochs} disabled={busy} onChange={e => setEpochs(Number(e.target.value))}>
              {[1, 3, 5, 10, 20].map(n => <option key={n}>{n}</option>)}
            </select>
          </label>
          <small>One epoch covers the training set once. Batch size 64 · Adam · learning rate 0.003 · seed 42</small>
          <label>Worker key (if configured)
            <input type="password" autoComplete="off" value={apiKey} disabled={busy}
              onChange={e => { onKey(e); setUrl(""); setMetrics([]); setStatus(""); setGpu(null); }} />
          </label>
          {busy ? <button className="cancel" onClick={cancel}>Cancel training</button> :
            <button className="primary" onClick={train}>Start training</button>}
          {error && <p role="alert" className="error">{error}</p>}
          {url && <a className="primary" href={url} download="digits-training.zip">Download weights and metrics</a>}
        </section>
        <section><h2>Validation by epoch</h2>
          {metrics.length ? <div className="runs"><table>
            <thead><tr><th>Epoch</th><th>Loss</th><th>Accuracy</th><th>Peak allocated</th></tr></thead>
            <tbody>{metrics.map(row => <tr key={row.epoch}><td>{row.epoch}</td><td>{row.loss.toFixed(4)}</td>
              <td>{(100 * row.accuracy).toFixed(2)}%</td><td>{row.vram_mib == null ? "—" : row.vram_mib.toFixed(1) + " MiB"}</td></tr>)}</tbody>
          </table></div> : <p>Metrics appear after the first epoch.</p>}
        </section>
      </div>
      <aside><section className="monitor"><h2>Training progress</h2>
        <progress aria-label="Epochs completed" value={url ? epochs : metrics.length} max={epochs}/>
        <p role="status">{status || "Ready for a trusted CUDA worker."}</p>
        {busy && gpu && <p>GPU {gpu.index} · {gpu.load ?? "—"}% load · {gpu.used ?? "—"} MiB in use</p>}
        <small>Requires the renderverse-train:1 image. Only this built-in experiment is enabled. The ZIP contains model.safetensors and metrics.json.</small>
      </section></aside>
    </div>
  </>;
}
