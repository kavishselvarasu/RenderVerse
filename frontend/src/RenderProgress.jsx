import { Help } from "./Controls";

function timeLeft(seconds) {
  if (seconds === null) return "Timing first frame…";
  if (seconds === 0) return "Updating…";
  if (seconds < 60) return "~" + seconds + " s";
  return "~" + Math.floor(seconds / 60) + " min " + seconds % 60 + " s";
}

function reading(value, unit) {
  return value == null ? "—" : Math.round(value) + unit;
}

export default function RenderProgress({ status }) {
  const { done, total, frame, gpus, eta, stage } = status;
  const percent = Math.floor(100 * done / total);
  return <section className="monitor">
    <h2>{stage || (frame ? "Rendering frame " + frame : done === total ? "Checking output" : done ? "Next frame" : "Starting Blender")}</h2>
    <div>
      <div className="meter-label"><span>{done} of {total} frames saved</span><strong>{percent}%</strong></div>
      <progress aria-label="Frames saved" value={done} max={total} />
      {frame && status.sample && <p>Sample {status.sample} on this frame</p>}
      {done < total && <p>Render time left · {timeLeft(eta)}</p>}
    </div>
    {!stage && <>
      <h2>Worker GPU <Help name="Worker GPU">Device totals include other apps. Readings refresh about every two seconds. The estimate uses up to five recent frames and excludes encoding and download time.</Help></h2>
      {!gpus ? <small>Checking NVIDIA sensors…</small> : !gpus.length ?
        <small>GPU readings unavailable. Check nvidia-smi on the worker. Rendering can continue.</small> :
        gpus.map(gpu => <dl key={gpu.index}>
          <div><dt>GPU {gpu.index} load</dt><dd>{reading(gpu.load, "%")}</dd></div>
          <div><dt>VRAM</dt><dd>{reading(gpu.used, "")} / {reading(gpu.total, " MiB")}</dd></div>
          <div><dt>Temperature</dt><dd>{reading(gpu.temp, " °C")}</dd></div>
          <div><dt>Power</dt><dd>{reading(gpu.power, " W")}</dd></div>
        </dl>)}
    </>}
  </section>;
}
