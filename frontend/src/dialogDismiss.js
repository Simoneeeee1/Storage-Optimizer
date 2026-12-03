// Il backdrop di un <dialog> invia gli eventi al dialog stesso.
// Controlliamo anche le coordinate: il suo bordo e il padding sono interni.
export function isBackdropPointer(event) {
  if (event.target !== event.currentTarget || event.button !== 0) return false;
  const rect = event.currentTarget.getBoundingClientRect();
  return event.clientX < rect.left || event.clientX > rect.right
    || event.clientY < rect.top || event.clientY > rect.bottom;
}
