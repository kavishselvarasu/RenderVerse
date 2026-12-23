import { useId, useRef, useState } from "react";

const paths = {
  upload: "M12 16V3m-5 5 5-5 5 5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4",
  PNG: "M3 4h18v16H3zM3 17l5-5 4 4 4-5 5 6M9 9a1 1 0 1 1-2 0 1 1 0 1 1 2 0",
  MP4: "M3 5h18v14H3zM10 9l5 3-5 3z",
  ZIP: "M12 3 2 8l10 5 10-5zM2 12l10 5 10-5M2 16l10 5 10-5",
  cube: "M12 2 2 7.5v10L12 23l10-5.5v-10zM2 7.5l10 5.6 10-5.6M12 13v10M7 5l10 5.5",
};

export function Icon({ name }) {
  return <svg width="23" height="23" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" strokeLinecap="round" aria-hidden="true"><path d={paths[name]} /></svg>;
}

export function Help({ name, children }) {
  const id = useId();
  const trigger = useRef(null);
  const [position, setPosition] = useState(null);
  function show() {
    const box = trigger.current.getBoundingClientRect();
    const width = Math.min(266, window.innerWidth - 32);
    const left = Math.max(16, Math.min(box.left - 18, window.innerWidth - width - 16));
    setPosition({ width, left: left - box.left, ...(box.top < 155 ? { top: 28 } : { bottom: 28 }) });
  }
  const hide = () => setPosition(null);
  return (
    <span className="hint" onMouseEnter={show} onMouseLeave={hide}>
      <button type="button" className="info" ref={trigger} aria-label={name + " help"}
        aria-describedby={id} aria-expanded={!!position} onFocus={show} onBlur={hide}
        onClick={show} onKeyDown={e => { if (e.key === "Escape") hide(); }}>i</button>
      <span role="tooltip" hidden={!position} id={id} style={position}>{children}</span>
    </span>
  );
}

export function Field({ label, tip, children }) {
  return <div className="field">
    <div className="caption"><label htmlFor={children.props.id}>{label}</label><Help name={label}>{tip}</Help></div>
    {children}
  </div>;
}
