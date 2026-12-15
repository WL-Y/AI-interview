import { useEffect, useRef, type ReactNode } from "react";
import { X } from "lucide-react";
import type { Phase } from "@/stores/interview";

export const phases: Record<Phase, string> = {
  introduction: "自我介绍", project_deep_dive: "项目深挖", tech_foundation: "专业基础", q_and_a: "候选人反问",
};

export function Brand() {
  return <span className="brand" aria-label="Interview OS">
    <svg width="32" height="32" viewBox="0 0 32 32" fill="none" aria-hidden="true">
      <path d="M4 13v6M10 7v18M16 3v26M22 9v14M28 13v6" stroke="currentColor" strokeWidth="4.6" strokeLinecap="round"/>
    </svg>
    <span>Interview<span className="brand-os">OS</span></span>
  </span>;
}

export function Dialog({title, onClose, busy = false, children}: {
  title: string; onClose: () => void; busy?: boolean; children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { dialog.close(); document.body.style.overflow = previous; };
  }, []);
  return <dialog ref={ref} aria-label={title} className="dialog" onCancel={e => {
    e.preventDefault();
    if (!busy) onClose();
  }} onClick={e => {
    if (e.target === e.currentTarget && !busy) onClose();
  }}>
    <div className="dialog-body">
      <div className="dialog-top"><h2>{title}</h2>
        <button type="button" className="icon" aria-label="关闭" disabled={busy} onClick={onClose}><X size={20}/></button>
      </div>
      {children}
    </div>
  </dialog>;
}

export function Wave() {
  return <svg viewBox="0 0 660 200" preserveAspectRatio="none" aria-hidden="true" className="wave">
    <defs>
      <linearGradient id="thread"><stop stopColor="#547dfe" stopOpacity="0"/>
        <stop offset=".32" stopColor="#7199ff"/><stop offset=".65" stopColor="#345df5"/><stop offset="1" stopColor="#789dff"/>
      </linearGradient>
    </defs>
    {Array.from({length: 62}, (_, i) => {
      const t = i / 61;
      return <path key={i} stroke="url(#thread)" fill="none" strokeWidth=".88" opacity={.52 + .35*t}
        d={`M0 116 C142 ${126+80*t} 196 ${-8+252*t} 302 ${85+38*t} S432 ${288-382*t} 534 ${109-15*t} S647 ${-14+265*t} 708 ${90-25*t}`}/>;
    })}
  </svg>;
}
