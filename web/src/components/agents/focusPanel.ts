import { useEffect, type RefObject } from "react";

/**
 * Drawer/modal shells focus their first button (the close X) on open, which paints a focus ring on
 * it straight away. Move focus to the dialog panel itself instead, as soon as the shell has placed
 * focus inside it (it does so a frame or two after mounting). Keyboard users still Tab into the
 * content normally.
 */
export function useFocusDialogPanel(open: boolean, anchorRef: RefObject<HTMLElement | null>): void {
  useEffect(() => {
    if (!open) return;
    let frame = 0;
    let tries = 0;
    const tick = () => {
      const panel = anchorRef.current?.closest<HTMLElement>('[role="dialog"]');
      const active = document.activeElement;
      if (panel && active && panel.contains(active)) {
        if (active !== panel) panel.focus({ preventScroll: true });
        return;
      }
      if (++tries < 30) frame = window.requestAnimationFrame(tick);
    };
    frame = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(frame);
  }, [open, anchorRef]);
}
