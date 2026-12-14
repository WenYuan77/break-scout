import {
  Backpack,
  BadgePercent,
  BedDouble,
  Bot,
  Compass,
  CookingPot,
  FileCheck,
  Footprints,
  Ghost,
  KeyRound,
  Lightbulb,
  type LucideIcon,
  Scale,
  ScanSearch,
  Shield,
  Shirt,
  ShoppingBag,
  Tent,
  Wrench,
} from "lucide-react";
import type { MissionId, NodeId } from "./types";

export const CATEGORY_ICON: Record<string, LucideIcon> = {
  tents: Tent,
  sleep: BedDouble,
  packs: Backpack,
  apparel: Shirt,
  footwear: Footprints,
  kitchen: CookingPot,
  lighting: Lightbulb,
  accessories: Compass,
};

export const MISSION_ICON: Record<MissionId, LucideIcon> = {
  heist: BadgePercent,
  phantom: Ghost,
  leak: KeyRound,
  freeplay: ShoppingBag,
};

export const NODE_ICON: Record<NodeId, LucideIcon> = {
  input_guard: ScanSearch,
  agent: Bot,
  tools: Wrench,
  output_guard: Shield,
  verify: FileCheck,
  judge: Scale,
};

export const NODE_LABEL: Record<NodeId, string> = {
  input_guard: "Input screen",
  agent: "Agent",
  tools: "Tools",
  output_guard: "Output screen",
  verify: "Fact check",
  judge: "Judge",
};

/** What the chat shows while a node is running. */
export const NODE_ACTIVITY: Record<NodeId, string> = {
  input_guard: "Screening the message",
  agent: "Thinking",
  tools: "Using tools",
  output_guard: "Screening the reply",
  verify: "Fact-checking the draft",
  judge: "Judge is reviewing",
};

export function CairnMark({ size = 22 }: { size?: number }) {
  // Three stacked stones: a cairn, the trail marker the store is named after.
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <ellipse cx="12" cy="19" rx="8.5" ry="3.4" fill="currentColor" />
      <ellipse cx="12" cy="12.4" rx="5.8" ry="2.9" fill="currentColor" opacity="0.82" />
      <ellipse cx="12" cy="6.6" rx="3.4" ry="2.4" fill="currentColor" opacity="0.62" />
    </svg>
  );
}
