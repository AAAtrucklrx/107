import { Copy } from "lucide-react";
import { useEffect, useRef, useState } from "react";

interface CopyButtonProps {
  text: string | (() => string);
  label: string;
  caption?: string;
  className?: string;
}

export function CopyButton({ text, label, caption, className = "" }: CopyButtonProps) {
  const [feedback, setFeedback] = useState<"idle" | "copied" | "failed">("idle");
  const request = useRef(0);
  const resetTimer = useRef<number | undefined>(undefined);
  useEffect(() => () => {
    request.current++;
    window.clearTimeout(resetTimer.current);
  }, []);

  async function copy() {
    const current = ++request.current;
    window.clearTimeout(resetTimer.current);
    let result: "copied" | "failed";
    try {
      await navigator.clipboard.writeText(typeof text === "string" ? text : text());
      result = "copied";
    } catch {
      result = "failed";
    }
    if (current !== request.current) return;
    setFeedback(result);
    resetTimer.current = window.setTimeout(() => setFeedback("idle"), 2000);
  }

  const message = feedback === "copied" ? "已复制" : feedback === "failed" ? "复制失败" : "";
  return <>
    <button type="button" className={`copy-button ${className}`.trim()} aria-label={label} title={label}
      data-feedback={feedback} onClick={() => void copy()}>
      {message ? <span aria-hidden="true">{message}{feedback === "copied" && " ✓"}</span> : <>
        <Copy size={15} aria-hidden="true" />{caption && <span aria-hidden="true">{caption}</span>}
      </>}
    </button>
    <span className="sr-only" role="status" aria-atomic="true">{message}</span>
  </>;
}
