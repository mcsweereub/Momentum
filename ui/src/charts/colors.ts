// Colour by meaning, the same everywhere: each habit keeps its own palette slot (habit.color,
// chosen when it's created), so a filter never repaints a habit. Values are CSS variables: SVG
// attributes don't take var(), so marks set them through `style`.

export const slot = (i: number) => `var(--mom-p${((i % 8) + 8) % 8})`;
export const ACCENT = "var(--mom-accent)";
export const MUTED = "var(--mom-muted-mark)";
export const FG = "var(--mom-fg)";
export const DANGER = "var(--mom-danger)";
export const POSITIVE = "var(--mom-positive)";
/** The habit's colour, lighter: "partly met" (a full fill is met, an outline is missed). */
export const tint = (color: string) => `color-mix(in srgb, ${color} 30%, transparent)`;
