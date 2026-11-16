import { createContext, useContext, useLayoutEffect, useState, type ReactNode } from "react";
import frog from "./assets/naiwa-main.png";

export { default as familyLaughSrc } from "./assets/naiwa-laugh-hub.gif";

export type VisualStyle = "frog" | "ustc";
export type FamilyCharacterId = "frog";
export const familyCharacters: readonly { id: FamilyCharacterId; name: string; src: string; line: string }[] = [
  { id: "frog", name: "奶蛙", src: frog, line: "今天也开心一点" },
];
const preferenceKey = "xiaowa-visual-style";
const characterKey = "xiaowa-family-character";
function savedStyle(): VisualStyle {
  try { return localStorage.getItem(preferenceKey) === "ustc" ? "ustc" : "frog"; }
  catch { return "frog"; }
}
const AppearanceContext = createContext<{
  style: VisualStyle;
  setStyle: (style: VisualStyle) => void;
  character: FamilyCharacterId;
  setCharacter: (character: FamilyCharacterId) => void;
}>({ style: "frog", setStyle: () => {}, character: "frog", setCharacter: () => {} });
export const useAppearance = () => useContext(AppearanceContext);

/** Visual preferences only. Switching style never remounts the session or chat. */
export function AppearanceProvider({ children }: { children: ReactNode }) {
  const [style, setStyle] = useState<VisualStyle>(savedStyle);
  useLayoutEffect(() => {
    document.documentElement.dataset.style = style;
    try { localStorage.setItem(preferenceKey, style); } catch { /* Appearance also works without persistent storage. */ }
  }, [style]);
  useLayoutEffect(() => {
    // Normalize earlier family selections without changing identity or chat state.
    try { localStorage.setItem(characterKey, "frog"); } catch { /* The frog also works without persistent storage. */ }
  }, []);
  return <AppearanceContext.Provider value={{ style, setStyle, character: "frog", setCharacter: () => {} }}>{children}</AppearanceContext.Provider>;
}
