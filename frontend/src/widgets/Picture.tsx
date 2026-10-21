// An image the owner uploaded (images.py), from our origin, with its alt text, caption
// and credit. Its width and height reserve its space, so the page doesn't jump as it loads.
import type { ImagePayload } from "../types";

export function Picture({ w }: { w: ImagePayload }) {
  return (
    <figure className="figure image-figure">
      {w.src ? (
        <img src={w.src} alt={w.alt} width={w.width} height={w.height} loading="lazy" decoding="async" />
      ) : (
        <div className="empty">This image hasn't been uploaded.</div>
      )}
      {(w.caption || w.credit) && (
        <figcaption>
          {w.caption}
          {w.credit && <span className="image-credit">{w.credit}</span>}
        </figcaption>
      )}
    </figure>
  );
}
