export const THEME_STORAGE_KEY = "subutai-theme";

export const THEME_OPTIONS = ["system", "light", "dark"] as const;

export type ThemeMode = (typeof THEME_OPTIONS)[number];
