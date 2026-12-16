/** When a paper was handed in (the server sends UTC, sometimes without the Z). */
export function when(created: string): string {
  const at = new Date(created + (created.endsWith("Z") ? "" : "Z"));
  const time = at.toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" });
  const today = new Date();
  if (at.toDateString() === today.toDateString()) return `Hôm nay ${time}`;
  // dd/mm written out: vi-VN in Chrome joins day and month with "-"
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(at.getDate())}/${pad(at.getMonth() + 1)} ${time}`;
}
