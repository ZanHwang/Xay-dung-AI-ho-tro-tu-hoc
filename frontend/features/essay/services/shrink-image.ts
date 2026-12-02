/**
 * G 6.2: a large photo is made smaller in the browser before upload; a small
 * one (an image saved from Messenger / Zalo is usually already ~1–2 MP and
 * compressed) is sent untouched, so it is not compressed a second time.
 *
 * The server turns every page into an image of at most 2000 px on its long
 * side anyway, so 2048 px loses nothing it would have read; the upload is
 * smaller and faster on mobile data, and a photo over the 8 MB limit fits.
 */
export const MAX_SIDE = 2048;
export const MAX_BYTES = 1.5 * 1024 * 1024;
export const JPEG_QUALITY = 0.85;

export interface ShrinkPlan { width: number; height: number }

/** The size to re-encode a photo at, or null to send it as it is. */
export function shrinkPlan(width: number, height: number, bytes: number): ShrinkPlan | null {
  const long = Math.max(width, height);
  if (!(width > 0 && height > 0) || (long <= MAX_SIDE && bytes <= MAX_BYTES)) return null;
  const scale = Math.min(1, MAX_SIDE / long);
  return { width: Math.round(width * scale), height: Math.round(height * scale) };
}

function jpegName(name: string): string {
  return /\.(jpe?g|png)$/i.test(name) ? name.replace(/\.(jpe?g|png)$/i, ".jpg") : `${name}.jpg`;
}

/** The photo to upload: re-encoded as JPEG when large, else the file itself.
 * Never fails: on any problem (old browser, unreadable image) the original goes. */
export async function shrinkImage(file: File): Promise<File> {
  if (!/^image\/(jpeg|png)$/.test(file.type) || typeof createImageBitmap !== "function" || typeof document === "undefined") {
    return file;
  }
  let bitmap: ImageBitmap | undefined;
  try {
    // the photo upright as the camera took it (EXIF orientation)
    bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
    const plan = shrinkPlan(bitmap.width, bitmap.height, file.size);
    if (!plan) return file;
    const canvas = document.createElement("canvas");
    canvas.width = plan.width;
    canvas.height = plan.height;
    const context = canvas.getContext("2d");
    if (!context) return file;
    context.fillStyle = "#fff"; // a transparent PNG becomes white paper, not black
    context.fillRect(0, 0, plan.width, plan.height);
    context.drawImage(bitmap, 0, 0, plan.width, plan.height);
    const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", JPEG_QUALITY));
    if (!blob || blob.size >= file.size) return file;
    return new File([blob], jpegName(file.name), { type: "image/jpeg", lastModified: file.lastModified });
  } catch {
    return file;
  } finally {
    bitmap?.close();
  }
}
