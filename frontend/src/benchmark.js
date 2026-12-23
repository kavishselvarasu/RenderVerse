// Only actual polls and frame writes are observations. Progress updates reuse old GPU values.
export function csvReport(item) {
  const { readings, engine, samples, first, last, fps } = item.benchmark;
  const rows = ["run_id,engine,requested_samples,start_frame,end_frame,format,fps,event,elapsed_s,frame,frame_s,gpu_index,load_pct,vram_used_mib,vram_total_mib,temp_c,power_w"];
  for (const event of readings) {
    const base = [item.id, engine, samples, first, last, item.format, fps];
    if (event.written) {
      rows.push([...base, "frame", event.elapsed, event.written, event.seconds, ...Array(6)].join(","));
    } else {
      for (const gpu of event.gpus.length ? event.gpus : [{}]) {
        rows.push([...base, "poll", event.elapsed, event.frame, null, gpu.index, gpu.load,
          gpu.used, gpu.total, gpu.temp, gpu.power].join(","));
      }
    }
  }
  const extra = [item.benchmark.preview ? "preview" : "standard", item.timings?.queue, item.timings?.blender,
    item.timings?.output, item.elapsed?.toFixed(3)];
  return rows.map((row, i) => row + "," + (i ? extra.join(",") :
    "mode,queue_s,blender_s,output_s,total_s")).join("\r\n") + "\r\n";
}
