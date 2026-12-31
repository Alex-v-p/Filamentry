/** The grab line and the title row; further down a finger scrolls the content. */
const GRAB_HEIGHT_PX = 64;

const CLOSES_FROM_PX = 80;

export interface SheetDrag {
  isSheet: () => boolean;
  /** Returns false when the sheet stays open. */
  close: () => boolean;
}

/** Dragging a sheet down closes it. Returns the function that stops listening. */
export function dragSheetDown(sheet: HTMLElement, options: SheetDrag): () => void {
  let startY: number | null = null;

  const moveTo = (distance: number) => {
    sheet.style.transform = distance > 0 ? `translateY(${distance}px)` : '';
  };

  const start = (event: PointerEvent) => {
    const fromTop = event.clientY - sheet.getBoundingClientRect().top;
    const isOnButton = (event.target as Element).closest('button, a, input');

    if (options.isSheet() && event.isPrimary && fromTop <= GRAB_HEIGHT_PX && !isOnButton) {
      startY = event.clientY;
      sheet.setPointerCapture?.(event.pointerId);
    }
  };

  const move = (event: PointerEvent) => {
    if (startY !== null) {
      moveTo(event.clientY - startY);
    }
  };

  const end = (event: PointerEvent) => {
    if (startY === null) {
      return;
    }

    const distance = event.clientY - startY;

    startY = null;

    if (event.type === 'pointercancel' || distance < CLOSES_FROM_PX || !options.close()) {
      moveTo(0);
    }
  };

  sheet.addEventListener('pointerdown', start);
  sheet.addEventListener('pointermove', move);
  sheet.addEventListener('pointerup', end);
  sheet.addEventListener('pointercancel', end);

  return () => {
    sheet.removeEventListener('pointerdown', start);
    sheet.removeEventListener('pointermove', move);
    sheet.removeEventListener('pointerup', end);
    sheet.removeEventListener('pointercancel', end);
  };
}
