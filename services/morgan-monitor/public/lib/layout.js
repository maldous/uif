/** Exact axial hex geometry. Capacity is never a claim of assignment/liveness. */
export const DIRECTIONS = [
  [1, 0],
  [0, 1],
  [-1, 1],
  [-1, 0],
  [0, -1],
  [1, -1],
];
export const CLOUD_RING = [
  [0, -1],
  [1, -1],
  [1, 0],
  [0, 1],
  [-1, 1],
  [-1, 0],
];
export const keyOf = (q, r) => `${q},${r}`;
export const distance = (q, r) =>
  Math.max(Math.abs(q), Math.abs(r), Math.abs(q + r));
export function axialToPixel(q, r, size = 34) {
  return { x: 1.5 * size * q, y: Math.sqrt(3) * size * (r + q / 2) };
}
export function vertices(x, y, size = 34) {
  return Array.from({ length: 6 }, (_, i) => ({
    x: x + size * Math.cos((i * Math.PI) / 3),
    y: y + size * Math.sin((i * Math.PI) / 3),
  }));
}
export function hexagon(radius) {
  const out = [];
  for (let q = -radius; q <= radius; q++)
    for (
      let r = Math.max(-radius, -q - radius);
      r <= Math.min(radius, -q + radius);
      r++
    )
      out.push({ q, r });
  return out;
}
const angular = (a, b) =>
  Math.atan2(axialToPixel(a.q, a.r).y, axialToPixel(a.q, a.r).x) -
  Math.atan2(axialToPixel(b.q, b.r).y, axialToPixel(b.q, b.r).x);
function voiceRegion() {
  const allowed = new Set(
    hexagon(3)
      .filter((c) => c.q < 0 && distance(c.q, c.r) > 1)
      .map((c) => keyOf(c.q, c.r)),
  );
  const queue = [{ q: -2, r: 1 }],
    seen = new Set(),
    out = [];
  while (queue.length && out.length < 10) {
    const c = queue.shift(),
      key = keyOf(c.q, c.r);
    if (seen.has(key) || !allowed.has(key)) continue;
    seen.add(key);
    out.push(c);
    const next = DIRECTIONS.map(([dq, dr]) => ({
      q: c.q + dq,
      r: c.r + dr,
    })).sort(
      (a, b) => distance(a.q, a.r) - distance(b.q, b.r) || angular(a, b),
    );
    queue.push(...next);
  }
  return out;
}
export function capacityLayout() {
  const cells = hexagon(5),
    byKey = new Map(cells.map((c) => [keyOf(c.q, c.r), c]));
  const assign = (q, r, group, id, extra = {}) =>
    Object.assign(byKey.get(keyOf(q, r)), { group, id, ...extra });
  assign(0, 0, "morgan", "morgan");
  CLOUD_RING.forEach(([q, r], i) =>
    assign(q, r, "cloud", `cloud-${String.fromCharCode(65 + i)}`, {
      alias: String.fromCharCode(65 + i),
    }),
  );
  const voice = voiceRegion();
  voice.forEach(({ q, r }, i) =>
    assign(q, r, "voice", `voice-${i + 1}`, { topicIndex: i }),
  );
  voice.forEach(({ q, r }, i) =>
    assign(-q, r + q, "chat", `chat-${i + 1}`, { topicIndex: i }),
  );
  cells
    .filter((c) => !c.group)
    .sort((a, b) => distance(a.q, a.r) - distance(b.q, b.r) || angular(a, b))
    .forEach((c, i) =>
      Object.assign(c, {
        group: "foo",
        id: `foo-${i + 1}`,
        alias: String(i + 1),
      }),
    );
  return cells;
}
export function layoutFor(
  snapshot,
  { layout = "hexagon", selected = null } = {},
) {
  const all = capacityLayout();
  if (layout !== "focus") return all;
  const slots = new Map((snapshot.slots || []).map((s) => [s.id, s]));
  return all.filter(
    (c) =>
      c.group === "cloud" ||
      c.group === "morgan" ||
      c.id === selected ||
      (c.group === "foo" && slots.get(c.id)?.assignment === "assigned") ||
      ((c.group === "voice" || c.group === "chat") &&
        (snapshot.conversationTopics?.[c.group]?.length || 0) > c.topicIndex),
  );
}
export function boundaries(cells, size = 34) {
  const byKey = new Map(cells.map((c) => [keyOf(c.q, c.r), c])),
    seen = new Set(),
    inner = [],
    outer = [];
  for (const cell of cells) {
    const { x, y } = axialToPixel(cell.q, cell.r, size),
      v = vertices(x, y, size);
    DIRECTIONS.forEach(([dq, dr], edge) => {
      const neighbour = byKey.get(keyOf(cell.q + dq, cell.r + dr));
      if (neighbour?.group === cell.group) return;
      const a = v[edge],
        b = v[(edge + 1) % 6],
        key = [
          `${a.x.toFixed(5)},${a.y.toFixed(5)}`,
          `${b.x.toFixed(5)},${b.y.toFixed(5)}`,
        ]
          .sort()
          .join("|");
      if (seen.has(key)) return;
      seen.add(key);
      (neighbour ? inner : outer).push({ a, b });
    });
  }
  return { inner, outer };
}
export function bounds(cells, size = 34) {
  const points = cells.flatMap((c) => {
    const p = axialToPixel(c.q, c.r, size);
    return vertices(p.x, p.y, size);
  });
  return {
    minX: Math.min(...points.map((p) => p.x)),
    maxX: Math.max(...points.map((p) => p.x)),
    minY: Math.min(...points.map((p) => p.y)),
    maxY: Math.max(...points.map((p) => p.y)),
  };
}
