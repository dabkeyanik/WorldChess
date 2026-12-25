import { useEffect, useRef } from 'react';

// Overlays that close on Escape, newest last: one key press closes only the
// overlay on top.
const openOverlays: Array<{ current: () => void }> = [];
let listening = false;

function closeTopOverlay(event: KeyboardEvent) {
  if (event.key !== 'Escape' || event.defaultPrevented) return;
  openOverlays[openOverlays.length - 1]?.current();
}

/** Close an overlay when the player presses Escape. */
export default function useEscapeToClose(onClose: () => void) {
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    openOverlays.push(closeRef);
    if (!listening) { window.addEventListener('keydown', closeTopOverlay); listening = true; }
    return () => {
      openOverlays.splice(openOverlays.indexOf(closeRef), 1);
      if (!openOverlays.length) { window.removeEventListener('keydown', closeTopOverlay); listening = false; }
    };
  }, []);
}
