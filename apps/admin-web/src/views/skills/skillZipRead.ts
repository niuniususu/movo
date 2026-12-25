/**
 * Minimal ZIP reader for Skill packages exported by admin-api
 * (`GET /api/skills/{id}/export-skill-zip`).
 *
 * The directory file API only lists paths and sizes, so the ordinary editor
 * reads existing text resources out of the exported ZIP to show their content
 * for editing. Only stored (0) and deflate (8) entries are supported — the
 * backend writes deterministic deflated entries; ZIP64/encrypted entries are
 * ignored. `DecompressionStream('deflate-raw')` is available in current
 * Chromium/Edge/Firefox/Safari.
 */

const EOCD_SIGNATURE = 0x06054b50;
const CENTRAL_SIGNATURE = 0x02014b50;
const LOCAL_SIGNATURE = 0x04034b50;

async function inflateRaw(data: Uint8Array): Promise<Uint8Array> {
  const Ctor = (globalThis as { DecompressionStream?: new (format: string) => DecompressionStream }).DecompressionStream;
  if (!Ctor) throw new Error('DecompressionStream is not available in this browser');
  const stream = new Blob([data]).stream().pipeThrough(new Ctor('deflate-raw'));
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

/** Read every file entry of a ZIP archive as UTF-8 text. Directories are skipped. */
export async function readZipTextEntries(buffer: ArrayBuffer): Promise<Record<string, string>> {
  const bytes = new Uint8Array(buffer);
  const view = new DataView(buffer);
  if (bytes.length < 22) throw new Error('ZIP archive is empty or truncated');

  // Locate the End Of Central Directory record (may be followed by a comment).
  let eocd = -1;
  const minEocd = Math.max(0, bytes.length - 22 - 0xffff);
  for (let i = bytes.length - 22; i >= minEocd; i--) {
    if (view.getUint32(i, true) === EOCD_SIGNATURE) { eocd = i; break; }
  }
  if (eocd < 0) throw new Error('Not a ZIP archive (missing central directory)');

  const entryCount = view.getUint16(eocd + 10, true);
  const directoryOffset = view.getUint32(eocd + 16, true);
  const decoder = new TextDecoder('utf-8');
  const entries: Record<string, string> = {};

  let cursor = directoryOffset;
  for (let index = 0; index < entryCount; index++) {
    if (cursor + 46 > bytes.length || view.getUint32(cursor, true) !== CENTRAL_SIGNATURE) break;
    const method = view.getUint16(cursor + 10, true);
    const compressedSize = view.getUint32(cursor + 20, true);
    const nameLength = view.getUint16(cursor + 28, true);
    const extraLength = view.getUint16(cursor + 30, true);
    const commentLength = view.getUint16(cursor + 32, true);
    const localOffset = view.getUint32(cursor + 42, true);
    const name = decoder.decode(bytes.subarray(cursor + 46, cursor + 46 + nameLength));
    cursor += 46 + nameLength + extraLength + commentLength;

    if (!name || name.endsWith('/')) continue;
    if (localOffset + 30 > bytes.length || view.getUint32(localOffset, true) !== LOCAL_SIGNATURE) continue;
    const localNameLength = view.getUint16(localOffset + 26, true);
    const localExtraLength = view.getUint16(localOffset + 28, true);
    const dataStart = localOffset + 30 + localNameLength + localExtraLength;
    const dataEnd = dataStart + compressedSize;
    if (dataEnd > bytes.length) continue;
    const compressed = bytes.subarray(dataStart, dataEnd);
    try {
      let content: Uint8Array;
      if (method === 0) content = compressed;
      else if (method === 8) content = await inflateRaw(compressed);
      else continue;
      entries[name] = decoder.decode(content);
    } catch {
      // A single unreadable entry must not hide the rest of the package.
    }
  }
  return entries;
}
