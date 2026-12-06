/** Returns the URL only if it is plain http(s); anything else (javascript:, data:, ...) becomes null. */
export function safeUrl(raw: string | null | undefined): string | null {
  if (!raw) return null;
  try {
    const u = new URL(raw.trim());
    return u.protocol === "http:" || u.protocol === "https:" ? u.toString() : null;
  } catch {
    return null;
  }
}

export function osmEmbedUrl(lat: number, lon: number): string {
  const d = 0.004;
  const bbox = [lon - d, lat - d, lon + d, lat + d].join(",");
  return `https://www.openstreetmap.org/export/embed.html?bbox=${bbox}&layer=mapnik&marker=${lat},${lon}`;
}

export function osmLink(lat: number, lon: number): string {
  return `https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=17/${lat}/${lon}`;
}

export function directionsLink(lat: number, lon: number): string {
  return `https://www.openstreetmap.org/directions?route=%3B${lat}%2C${lon}`;
}
