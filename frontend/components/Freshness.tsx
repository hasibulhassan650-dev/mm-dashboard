"use client";
import { useEffect, useState } from "react";
import { fmtDateTime, timeAgo } from "@/lib/format";

/** Small "Updated …" badge. Absolute time renders on server (hydration-safe);
 *  relative age is filled in after mount and refreshes every 60s. */
export default function Freshness({ updated, label = "Updated" }: { updated: string | null; label?: string }) {
  const [ago, setAgo] = useState<string>("");

  useEffect(() => {
    if (!updated) return;
    const tick = () => setAgo(timeAgo(updated));
    tick();
    const t = setInterval(tick, 60_000);
    return () => clearInterval(t);
  }, [updated]);

  // The badge used to vanish when the API did not answer, which reads as "nothing to worry about".
  if (!updated) return <span className="text-xs t-mute">Update time unknown: the data service did not say</span>;

  return (
    <span className="inline-flex items-center gap-1.5 text-xs t-mute" title={fmtDateTime(updated)}>
      <span className="w-1.5 h-1.5 rounded-full b-accent" />
      {label} {fmtDateTime(updated)}
      {ago && <span className="t-mute">· {ago}</span>}
    </span>
  );
}
