// Builds the home-screen icons in public/ from one SVG (run: node scripts/icons.mjs).
// iPhone ignores SVG icons, so it needs apple-touch-icon.png; Android wants 192/512 and a "maskable" one with padding.
import sharp from "sharp";

const art = (pad) => {
  const s = 512,
    inner = s - pad * 2,
    r = inner * 0.2;
  return Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" width="${s}" height="${s}" viewBox="0 0 ${s} ${s}">
  <rect width="${s}" height="${s}" fill="#1e1e1e"/>
  <rect x="${pad + 14}" y="${pad + 14}" width="${inner - 14}" height="${inner - 14}" rx="${r}" fill="#111"/>
  <rect x="${pad}" y="${pad}" width="${inner - 14}" height="${inner - 14}" rx="${r}" fill="#ffd23f" stroke="#111" stroke-width="12"/>
  <text x="${pad + (inner - 14) / 2}" y="${pad + (inner - 14) * 0.7}" text-anchor="middle" font-family="Arial, sans-serif"
        font-weight="700" font-size="${inner * 0.55}" fill="#111">D</text>
</svg>`);
};

const out = [
  ["public/apple-touch-icon.png", 180, 40],
  ["public/icon-192.png", 192, 40],
  ["public/icon-512.png", 512, 40],
  ["public/icon-maskable-512.png", 512, 96], // safe zone: Android crops maskable icons to a circle/squircle
];
for (const [file, size, pad] of out) {
  await sharp(art(pad)).resize(size, size).png().toFile(file);
  console.log("wrote", file);
}
