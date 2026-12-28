export function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  if (target.isContentEditable) {
    return true;
  }
  const tag = target.tagName.toLowerCase();
  if (tag === "input" || tag === "textarea" || tag === "select") {
    return true;
  }
  return target.closest('[role="textbox"], [role="combobox"]') !== null;
}

export const CHORD_ROUTES: Record<string, string> = {
  o: "/",
  a: "/alerts",
  n: "/network",
  m: "/models",
  p: "/privacy",
  t: "/typology",
  l: "/live",
};
