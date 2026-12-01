/** One server-sent event: its name and its JSON data. */
export type StreamEvent = { event: string; data: unknown };

/**
 * The complete events at the start of `buffer` (frames end with a blank
 * line), and the unfinished rest to keep until more text arrives.
 * Frames look like `event: delta\ndata: {"text": "…"}\n\n`.
 */
export function splitEvents(buffer: string): { events: StreamEvent[]; rest: string } {
  const normalized = buffer.replace(/\r\n/g, "\n");
  const frames = normalized.split("\n\n");
  const rest = frames.pop() ?? "";
  const events: StreamEvent[] = [];
  for (const frame of frames) {
    let event = "message";
    const data: string[] = [];
    for (const line of frame.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
    }
    if (!data.length) continue;
    try {
      events.push({ event, data: JSON.parse(data.join("\n")) });
    } catch {
      // A malformed frame is skipped, not fatal.
    }
  }
  return { events, rest };
}
