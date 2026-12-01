/**
 * Files already downloaded in this page, by id, so opening a document again
 * (the reader, the preview) does not fetch the whole file again. Bounded by
 * total size: the least recently used files go first. Lost on reload.
 */
export function createBlobCache(limitBytes: number) {
  const items = new Map<string, Blob>(); // insertion order = least recently used first
  let total = 0;

  function remove(id: string): void {
    const blob = items.get(id);
    if (!blob) return;
    items.delete(id);
    total -= blob.size;
  }

  return {
    get(id: string): Blob | undefined {
      const blob = items.get(id);
      if (blob) {
        items.delete(id);
        items.set(id, blob); // now the most recently used
      }
      return blob;
    },
    set(id: string, blob: Blob): void {
      remove(id);
      if (blob.size > limitBytes) return;
      items.set(id, blob);
      total += blob.size;
      for (const oldest of items.keys()) {
        if (total <= limitBytes) break;
        remove(oldest);
      }
    },
    delete: remove,
    /** Bytes held now (tests). */
    size: () => total,
  };
}

/** Downloaded documents: 150 MB at most (three files at the 50 MB upload limit). */
export const documentFiles = createBlobCache(150 * 1024 * 1024);
