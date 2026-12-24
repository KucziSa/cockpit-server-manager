// Minimal uncompressed ZIP writer. No network dependency, preserves dotfiles.
export function zipFiles(files) {
  const encoder = new TextEncoder(), chunks = [], central = [];
  let offset = 0;
  function crc32(bytes) {
    let crc = -1;
    for (const byte of bytes) {
      crc ^= byte;
      for (let n = 0; n < 8; n++) crc = (crc >>> 1) ^ (0xedb88320 & -(crc & 1));
    }
    return (crc ^ -1) >>> 0;
  }
  function header(size, values) {
    const bytes = new Uint8Array(size), view = new DataView(bytes.buffer);
    for (const [at, value, width] of values) width === 2 ? view.setUint16(at, value, true) : view.setUint32(at, value, true);
    return bytes;
  }
  for (const [name, content] of Object.entries(files)) {
    const path = encoder.encode(name), data = encoder.encode(content), crc = crc32(data);
    const local = header(30, [[0,0x04034b50,4],[4,20,2],[6,0x800,2],[14,crc,4],[18,data.length,4],[22,data.length,4],[26,path.length,2]]);
    chunks.push(local, path, data);
    central.push(header(46, [[0,0x02014b50,4],[4,20,2],[6,20,2],[8,0x800,2],[16,crc,4],[20,data.length,4],[24,data.length,4],[28,path.length,2],[42,offset,4]]), path);
    offset += local.length + path.length + data.length;
  }
  const size = central.reduce((sum, part) => sum + part.length, 0), count = Object.keys(files).length;
  return new Blob([...chunks, ...central, header(22, [[0,0x06054b50,4],[8,count,2],[10,count,2],[12,size,4],[16,offset,4]])], {type: 'application/zip'});
}
