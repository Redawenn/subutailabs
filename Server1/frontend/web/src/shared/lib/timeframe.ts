import { z } from "zod";

// Supported timeframes. Single source of truth: the same set as the backend Timeframe type
// and the DB CHECK constraints.
export const TIMEFRAMES = ["5m", "15m", "30m", "1h", "4h"] as const;

export type Timeframe = (typeof TIMEFRAMES)[number];

export const timeframeSchema = z.enum(TIMEFRAMES);

export const TIMEFRAME_TO_MINUTES: Record<Timeframe, number> = {
  "5m": 5,
  "15m": 15,
  "30m": 30,
  "1h": 60,
  "4h": 240
};
