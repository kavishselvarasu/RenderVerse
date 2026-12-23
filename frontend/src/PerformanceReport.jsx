import { useState } from "react";
import { csvReport } from "./benchmark";

function download(item) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([csvReport(item)], { type: "text/csv;charset=utf-8" }));
  link.download = "renderverse-" + item.id + ".csv";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}

function Plot({ label, points, unit, ceiling }) {
  const valid = points.filter(p => Number.isFinite(p.y));
  if (!valid.length) return null;
  const peak = Math.max(...valid.map(p => p.y));
  const top = Math.max(ceiling || 0, peak, 0.001);
  const end = points.at(-1).x;
  const x = p => 4 + 272 * p.x / (end || 1);
  const y = p => 68 - 64 * p.y / top;
  const path = points.map((p, i) => Number.isFinite(p.y)
    ? (Number.isFinite(points[i - 1]?.y) ? "L" : "M") + x(p) + " " + y(p) : "").join(" ");
  return <div className="plot">
    <div className="meter-label"><strong>{label}</strong><small>Peak {peak} {unit}</small></div>
    <svg viewBox="0 0 280 72" role="img" aria-label={label + " over time, peak " + peak + " " + unit}>
      <path d="M4 4H276 M4 36H276 M4 68H276" stroke="#dce3ef" />
      <path d={path} fill="none" stroke="currentColor" strokeWidth="2" />
      {valid.map((p, i) => <circle key={i} cx={x(p)} cy={y(p)} r="2.5" fill="currentColor">
        <title>{p.x} s · {p.y} {unit}</title>
      </circle>)}
    </svg>
    <small className="meter-label"><span>0 s</span><span>{end.toFixed(2)} s</span></small>
  </div>;
}

export default function PerformanceReport({ item }) {
  const [open, setOpen] = useState(false);
  const { readings, first, last } = item.benchmark;
  if (!readings.length) return <small>No performance readings received.</small>;
  const frames = readings.filter(r => r.written);
  const polls = readings.filter(r => r.poll);
  const devices = [...new Set(polls.flatMap(r => r.gpus.map(g => g.index)))];
  return <details className="benchmark" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>Performance report</summary>
    {open && <>
      <p>{frames.length} of {last - first + 1} frame timings received</p>
      {frames.length > 0 && <small>Mean frame time · {(frames.reduce((n, r) => n + r.seconds, 0) / frames.length).toFixed(3)} s</small>}
      <button onClick={() => download(item)}>Download CSV</button>
      <small>Export before reloading. Elapsed time starts at worker preparation and excludes queueing and encoding.</small>
      <Plot label="Frame time" points={frames.map(r => ({ x: r.elapsed, y: r.seconds }))} unit="s" />
      {!devices.length && <small>No GPU readings received.</small>}
      {devices.length > 0 && <small>Device readings include other apps. Each chart runs from zero to its own maximum, or 100% for load.</small>}
      {devices.map(index => <div key={index}>
        <h3>GPU {index}</h3>
        {[["load", "Load", "%"], ["used", "VRAM", "MiB"], ["temp", "Temperature", "°C"], ["power", "Power", "W"]].map(([key, label, unit]) =>
          <Plot key={key} label={label} unit={unit} ceiling={key === "load" ? 100 : null}
            points={polls.map(r => ({ x: r.elapsed, y: r.gpus.find(g => g.index === index)?.[key] }))} />)}
      </div>)}
    </>}
  </details>;
}
