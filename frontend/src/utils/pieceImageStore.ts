/** Storage for user-uploaded custom piece images (used by the "Images" piece theme). */

export const PIECE_TYPES = ['pawn', 'knight', 'bishop', 'rook', 'queen', 'king'];
export const PIECE_COLORS = ['white', 'black'];

export function pieceImageKey(color: string, type: string): string {
  return `${color}-${type}`;
}

/** Matches a filename like "White-King.png" or "black_pawn.PNG" to a piece key, e.g. "black-pawn". */
export function matchPieceFilename(filename: string): string | null {
  const base = filename.replace(/\.[^./]+$/, '').toLowerCase().replace(/[\s_]+/g, '-');
  for (const color of PIECE_COLORS) {
    for (const type of PIECE_TYPES) {
      if (base === pieceImageKey(color, type)) return pieceImageKey(color, type);
    }
  }
  return null;
}

const DB_NAME = 'wc_piece_images';
const STORE_NAME = 'pieces';

function openDB(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, 1);
    req.onupgradeneeded = () => {
      req.result.createObjectStore(STORE_NAME);
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

export async function saveCustomPieceImages(files: Record<string, Blob>): Promise<void> {
  const db = await openDB();
  await new Promise<void>((resolve, reject) => {
    const tx = db.transaction(STORE_NAME, 'readwrite');
    const store = tx.objectStore(STORE_NAME);
    for (const [key, blob] of Object.entries(files)) {
      store.put(blob, key);
    }
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
  db.close();
}

export async function loadCustomPieceImages(): Promise<Record<string, Blob>> {
  const db = await openDB();
  const result: Record<string, Blob> = {};
  await new Promise<void>((resolve, reject) => {
    const tx = db.transaction(STORE_NAME, 'readonly');
    const req = tx.objectStore(STORE_NAME).openCursor();
    req.onsuccess = () => {
      const cursor = req.result;
      if (cursor) {
        result[String(cursor.key)] = cursor.value as Blob;
        cursor.continue();
      } else {
        resolve();
      }
    };
    req.onerror = () => reject(req.error);
  });
  db.close();
  return result;
}

export async function clearCustomPieceImages(): Promise<void> {
  const db = await openDB();
  await new Promise<void>((resolve, reject) => {
    const tx = db.transaction(STORE_NAME, 'readwrite');
    tx.objectStore(STORE_NAME).clear();
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
  db.close();
}
