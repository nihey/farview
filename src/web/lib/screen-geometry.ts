export interface Size {
  width: number;
  height: number;
}

/** Scale that shows all of the content inside the view. */
export const fitScale = (content: Size, view: Size): number => {
  if (!content.width || !content.height || !view.width || !view.height) return 1;
  return Math.min(view.width / content.width, view.height / content.height);
};

interface Axis {
  /** Length of the scaled screen. */
  content: number;
  /** Length of the window onto it. */
  view: number;
  /** Pointer position on the scaled screen. */
  pointer: number;
  /** Where the screen starts now, relative to the window. */
  offset: number;
}

const POINTER_MARGIN = 0.2;

/** Where the screen should start on one axis so that the pointer stays in view. */
export const placeAxis = ({ content, view, pointer, offset }: Axis): number => {
  if (content <= view) return (view - content) / 2;
  const margin = view * POINTER_MARGIN;
  const followed = Math.min(Math.max(offset, margin - pointer), view - margin - pointer);
  // Adding 0 turns -0 into 0.
  return Math.min(Math.max(followed, view - content), 0) + 0;
};
