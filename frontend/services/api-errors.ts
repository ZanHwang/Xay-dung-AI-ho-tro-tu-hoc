/**
 * What the user reads when a request fails. The backend writes its own
 * messages in Vietnamese; request bodies it rejects (422) come from its
 * validation library in English, so the common kinds are turned into
 * Vietnamese here and anything else gets one plain sentence.
 */

export const DEFAULT_ERROR = "Không thể xử lý yêu cầu.";
export const INVALID_INPUT = "Thông tin gửi lên chưa hợp lệ.";
export const NETWORK_ERROR = "Không kết nối được máy chủ. Kiểm tra mạng rồi thử lại.";

type ValidationItem = {
  type?: string;
  loc?: (string | number)[];
  msg?: string;
  ctx?: { min_length?: number; max_length?: number };
};

const FIELD_NAMES: Record<string, string> = {
  email: "Email",
  username: "Email",
  password: "Mật khẩu",
  old_password: "Mật khẩu hiện tại",
  new_password: "Mật khẩu mới",
  confirm_password: "Mật khẩu nhập lại",
  full_name: "Họ tên",
  name: "Tên",
  title: "Tiêu đề",
  content: "Nội dung",
  question: "Câu hỏi",
  code: "Mã lớp",
};

function fieldName(item: ValidationItem): string {
  const last = item.loc?.at(-1);
  return (typeof last === "string" && FIELD_NAMES[last]) || "Nội dung";
}

/** One validation error (FastAPI 422 `detail` item) in Vietnamese. */
export function validationMessage(item: ValidationItem): string {
  const field = fieldName(item);
  const msg = item.msg ?? "";
  switch (item.type) {
    case "missing":
      return `Thiếu ${field.toLowerCase()}.`;
    case "string_too_short":
      return item.ctx?.min_length && item.ctx.min_length > 1
        ? `${field} cần ít nhất ${item.ctx.min_length} ký tự.`
        : `${field} không được để trống.`;
    case "string_too_long":
      return item.ctx?.max_length ? `${field} dài tối đa ${item.ctx.max_length} ký tự.` : `${field} quá dài.`;
    case "value_error":
      if (/email/i.test(msg)) return "Địa chỉ email không hợp lệ.";
      // The app's own validators raise Vietnamese messages ("Value error, ...").
      if (msg.startsWith("Value error, ")) return msg.slice("Value error, ".length);
      return INVALID_INPUT;
    default:
      return INVALID_INPUT;
  }
}

/** The message for a failed response's JSON body (`{detail}` or `{message}`). */
export function errorMessage(body: unknown): string {
  if (!body || typeof body !== "object") return DEFAULT_ERROR;
  const { detail, message } = body as { detail?: unknown; message?: unknown };
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const first = detail.find((item) => item && typeof item === "object") as ValidationItem | undefined;
    return first ? validationMessage(first) : INVALID_INPUT;
  }
  if (typeof message === "string" && message.trim()) return message;
  return DEFAULT_ERROR;
}
