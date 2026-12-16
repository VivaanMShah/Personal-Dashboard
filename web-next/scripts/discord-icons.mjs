// Discord art in the dashboard's style (run from web-next: node scripts/discord-icons.mjs) -> ../assets/discord/
// server.png = server icon, hermes.png = main bot avatar, admin.png = admin bot avatar, emoji-*.png = custom emoji for channels.
import sharp from "sharp";
import { mkdirSync } from "node:fs";

const OUT = "../assets/discord";
mkdirSync(OUT, { recursive: true });
const Y = "#ffd23f",
  K = "#111",
  D = "#1e1e1e",
  R = "#ff6b6b",
  W = "#fff";

// winged "H" on a 512 canvas, centred at (cx, cy), scale s
const wingedH = (cx = 256, cy = 256, s = 1, ink = K, wing = W) => `
<g transform="translate(${cx} ${cy}) scale(${s}) translate(-256 -256)" stroke-linejoin="round" stroke-linecap="round">
  ${[0, 1]
    .map(
      (m) => `<path transform="${m ? "translate(512 0) scale(-1 1)" : ""}"
     d="M182 182 L102 132 L118 166 L78 160 L106 196 L70 204 L112 226 L82 240 L182 252 Z"
     fill="${wing}" stroke="${ink}" stroke-width="12"/>`,
    )
    .join("")}
  <rect x="182" y="146" width="50" height="220" rx="8" fill="${ink}"/>
  <rect x="280" y="146" width="50" height="220" rx="8" fill="${ink}"/>
  <rect x="182" y="232" width="148" height="48" fill="${ink}"/>
</g>`;

const svg = (size, body) =>
  Buffer.from(
    `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}">${body}</svg>`,
  );

const lock = (x, y) => `
<g transform="translate(${x} ${y})">
  <circle r="70" fill="${W}" stroke="${K}" stroke-width="12"/>
  <path d="M-24 -6 V-24 A24 24 0 0 1 24 -24 V-6" fill="none" stroke="${K}" stroke-width="12" stroke-linecap="round"/>
  <rect x="-36" y="-8" width="72" height="54" rx="10" fill="${K}"/>
  <circle cy="14" r="8" fill="${Y}"/><rect x="-4" y="16" width="8" height="16" rx="3" fill="${Y}"/>
</g>`;

const art = {
  // server icon: the dashboard's yellow tile with a hard shadow
  "server.png": [
    512,
    `<rect width="512" height="512" fill="${D}"/>
    <rect x="70" y="70" width="400" height="400" rx="80" fill="${K}"/>
    <rect x="48" y="48" width="400" height="400" rx="80" fill="${Y}" stroke="${K}" stroke-width="14"/>
    ${wingedH(248, 252, 0.86)}`,
  ],
  // main bot: yellow, Discord crops it to a circle so everything sits in the middle
  "hermes.png": [512, `<rect width="512" height="512" fill="${Y}"/>${wingedH(256, 262, 0.92)}`],
  // admin bot: red so you never mix them up, with a lock
  "admin.png": [512, `<rect width="512" height="512" fill="${R}"/>${wingedH(236, 236, 0.8)}${lock(338, 346)}`],
};

// 128px custom emoji for the channels: yellow tile, thick black outline
const tile = (inner) =>
  `<rect x="8" y="8" width="112" height="112" rx="24" fill="${Y}" stroke="${K}" stroke-width="7"/>${inner}`;
const rays = [...Array(8)]
  .map((_, i) => {
    const a = (i * Math.PI) / 4,
      c = Math.cos(a),
      s = Math.sin(a);
    return `<line x1="${64 + c * 30}" y1="${64 + s * 30}" x2="${64 + c * 42}" y2="${64 + s * 42}" stroke="${K}" stroke-width="8" stroke-linecap="round"/>`;
  })
  .join("");
Object.assign(art, {
  "emoji-brief.png": [128, tile(`<circle cx="64" cy="64" r="19" fill="${W}" stroke="${K}" stroke-width="7"/>${rays}`)],
  "emoji-tasks.png": [
    128,
    tile(
      `<path d="M36 66 L56 86 L94 42" fill="none" stroke="${K}" stroke-width="13" stroke-linecap="round" stroke-linejoin="round"/>`,
    ),
  ],
  "emoji-markets.png": [
    128,
    tile(`<path d="M28 92 L52 66 L70 80 L98 44" fill="none" stroke="${K}" stroke-width="10" stroke-linecap="round" stroke-linejoin="round"/>
    <path d="M80 40 L102 40 L102 62" fill="none" stroke="${K}" stroke-width="10" stroke-linecap="round" stroke-linejoin="round"/>`),
  ],
  "emoji-news.png": [
    128,
    tile(
      `<path d="M72 22 L38 72 L60 72 L52 106 L92 52 L68 52 L78 22 Z" fill="${W}" stroke="${K}" stroke-width="7" stroke-linejoin="round"/>`,
    ),
  ],
  "emoji-alerts.png": [
    128,
    tile(`<path d="M64 28 C46 28 42 44 42 60 L42 76 L34 88 L94 88 L86 76 L86 60 C86 44 82 28 64 28 Z" fill="${W}" stroke="${K}" stroke-width="7" stroke-linejoin="round"/>
    <circle cx="64" cy="98" r="8" fill="${K}"/>`),
  ],
});

for (const [name, [size, body]] of Object.entries(art)) {
  await sharp(svg(size, body)).png().toFile(`${OUT}/${name}`);
  console.log("wrote", `${OUT}/${name}`);
}
