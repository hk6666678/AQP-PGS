import { useRef, useState, type ComponentPropsWithoutRef, type FormEvent } from "react";

type Field = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;

function fieldError(field: Field, maxFileBytes: number) {
  const label = field.getAttribute("aria-label") || field.labels?.[0]?.textContent?.trim() || "此项";
  const { validity } = field;
  if (validity.badInput) return `「${label}」请输入有效值`;
  if (validity.valueMissing || (field.required && !field.value.trim() &&
      !(field instanceof HTMLInputElement && field.type === "password"))) {
    return `请${field instanceof HTMLSelectElement || (field instanceof HTMLInputElement &&
      ["file", "checkbox", "radio"].includes(field.type)) ? "选择或确认" : "填写"}「${label}」`;
  }
  if (field instanceof HTMLInputElement && field.type === "file") {
    const file = field.files?.[0];
    if (!file) return "";
    const formats = field.accept.split(",").map(value => value.trim().toLowerCase()).filter(Boolean);
    if (formats.length && !formats.some(ext => file.name.toLowerCase().endsWith(ext))) {
      return `「${label}」仅支持 ${formats.join("、")} 文件`;
    }
    const sizeInMb = maxFileBytes > 0 && maxFileBytes % (1024 * 1024) === 0
      ? maxFileBytes / (1024 * 1024) : maxFileBytes / 1_000_000;
    if (!file.size) return `「${label}」文件为空，请重新选择`;
    if (file.size > maxFileBytes) return `「${label}」文件超过 ${sizeInMb} MB`;
  }
  if (field instanceof HTMLInputElement || field instanceof HTMLTextAreaElement) {
    if (field.value && field.minLength >= 0 && field.value.length < field.minLength)
      return `「${label}」至少需要 ${field.minLength} 个字符`;
    if (field.maxLength >= 0 && field.value.length > field.maxLength)
      return `「${label}」最多 ${field.maxLength} 个字符`;
  }
  if (validity.rangeUnderflow && field instanceof HTMLInputElement) return `「${label}」不能小于 ${field.min}`;
  if (validity.rangeOverflow && field instanceof HTMLInputElement) return `「${label}」不能大于 ${field.max}`;
  if (validity.patternMismatch) return field.title || `「${label}」格式不正确`;
  if (!validity.valid) return `「${label}」格式或数值不正确，请检查填写要求`;
  return "";
}

type Props = Omit<ComponentPropsWithoutRef<"form">, "onSubmit" | "noValidate"> & {
  onSubmit: (event: FormEvent<HTMLFormElement>) => void | Promise<void>;
  maxFileBytes?: number;
  validate?: (form: HTMLFormElement) => string | undefined;
};

export function ValidatedForm({ children, onSubmit, onChange, validate, maxFileBytes = 25 * 1024 * 1024, ...props }: Props) {
  const [error, setError] = useState("");
  const pending = useRef(false);

  return <form {...props} noValidate onChange={event => {
    const field = event.target;
    setError(field instanceof HTMLInputElement && field.type === "file" && field.files?.length
      ? fieldError(field, maxFileBytes) : "");
    onChange?.(event);
  }} onSubmit={async event => {
    event.preventDefault();
    if (pending.current) return;
    for (const field of Array.from(event.currentTarget.elements)) {
      if (!(field instanceof HTMLInputElement || field instanceof HTMLSelectElement ||
          field instanceof HTMLTextAreaElement) || !field.willValidate) continue;
      const message = fieldError(field, maxFileBytes);
      if (message) {
        setError(message);
        field.focus();
        return;
      }
    }
    const message = validate?.(event.currentTarget);
    setError(message ?? "");
    if (message) return;
    pending.current = true;
    try {
      await onSubmit(event);
    } finally {
      pending.current = false;
    }
  }}>
    {children}
    {error && <p className="error" role="alert">{error}</p>}
  </form>;
}
