import { useLayoutEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { parseWhose, type Whose } from "./api";

/** An API state that keeps its last loaded data while the next request loads, so a page
 *  stays on screen and keeps its place instead of blanking. An error still shows. */
export function useLastLoaded<T>(state: { data: T | null; error: Error | null; loading: boolean }) {
  const last = useRef<T | null>(null);
  if (state.data) last.current = state.data;
  return { ...state, data: state.error ? state.data : state.data ?? last.current };
}

/** An element's width in CSS pixels, kept current as it resizes: pass the first value as
 *  the element's `ref`. Charts draw at this width so their text stays its real size
 *  instead of scaling with a viewBox. */
export function useWidth<T extends HTMLElement>() {
  const [el, setEl] = useState<T | null>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    if (!el) return;
    setWidth(el.clientWidth);
    const ro = new ResizeObserver(([e]) => setWidth(e.contentRect.width));
    ro.observe(el);
    return () => ro.disconnect();
  }, [el]);
  return [setEl, width] as const;
}

const WHOSE_KEY = "rio.whose";

function storedWhose(): string | null {
  try { return window.localStorage.getItem(WHOSE_KEY); } catch { return null; }
}

/** Whose stats a page shows (the `side` URL parameter). A page opened without one uses
 *  the last side picked on any page, so the switch follows you from page to page; a
 *  side that arrives in a link isn't remembered, only one you pick. */
export function useWhose(): [Whose, (w: Whose) => void] {
  const [params, setParams] = useSearchParams();
  const whose = parseWhose(params.get("side") ?? storedWhose());
  const setWhose = (w: Whose) => {
    try { window.localStorage.setItem(WHOSE_KEY, w); } catch { /* private window: the URL still has it */ }
    const next = new URLSearchParams(params);
    next.set("side", w);
    setParams(next, { replace: true });
  };
  return [whose, setWhose];
}
