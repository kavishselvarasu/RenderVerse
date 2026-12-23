function seconds(value) {
  return Number.isFinite(value) ? value.toFixed(2) + " s" : "—";
}

export default function Dashboard({ history }) {
  if (!history.length) return <section><h2>Compare runs</h2><p>Complete a render to see timings here. Open the dashboard in this tab before refreshing.</p></section>;
  const frames = history.reduce((n, { benchmark: b }) => n + b.last - b.first + 1, 0);
  return <section>
    <h2>Compare runs</h2>
    <div className="stats">
      <div><small>Completed jobs</small><strong>{history.length}</strong></div>
      <div><small>Output frames</small><strong>{frames}</strong></div>
      <div><small>Latest total</small><strong>{seconds(history[0].elapsed)}</strong></div>
    </div>
    <div className="runs" tabIndex={0} role="region" aria-label="Run timings">
      <table>
        <thead><tr>{["Project", "Mode", "Frames", "Samples", "Queue", "Blender", "Output", "Total"].map(label => <th key={label}>{label}</th>)}</tr></thead>
        <tbody>{history.map(({ id, filename, benchmark: b, timings, elapsed, format }) =>
          <tr key={id}>
            <th scope="row">{filename}<small>{format} · {b.engine === "CYCLES" ? "Cycles" : "Eevee"}</small></th>
            <td>{b.preview ? "Preview" : "Standard"}</td>
            <td>{b.first}–{b.last}</td><td>{b.samples}</td>
            <td>{seconds(timings?.queue)}</td><td>{seconds(timings?.blender)}</td>
            <td>{seconds(timings?.output)}</td><td><strong>{seconds(elapsed)}</strong></td>
          </tr>)}</tbody>
      </table>
    </div>
    <small>Blender includes container startup. Output includes frame checks and encoding or packaging. Total includes access checks, transfer and storage. Compare runs with the same scene, camera and frame range.</small>
  </section>;
}
