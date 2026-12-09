export type Role =
  | "student"
  | "mentor"
  | "platform_admin"
  | "college_data_admin"
  | "college_analyst"
  | "school_data_admin"
  | "school_analyst";

export type AccountPreset = "ordinary" | "full";

export type User = {
  id: number;
  username: string;
  roles: Role[];
  active: boolean;
  school_view?: boolean;
  must_change_password?: boolean;
  version: number;
  business_permissions: string[];
  account_preset?: AccountPreset;
  account_scope?: "college" | "school";
  account_colleges?: string[];
  preset_college?: string;
};

export type Session = { user: User; csrf_token: string };

const statusMessages: Record<number, string> = {
  400: "提交内容不符合要求，请检查输入后重试",
  401: "登录信息无效或会话已过期，请重新登录",
  403: "当前账号没有执行此操作的权限",
  409: "记录已存在或版本已变化，请刷新后核对再试",
  413: "文件或请求内容超过大小上限",
  422: "提交内容未通过校验，请检查必填项、格式和范围",
};

export function apiErrorMessage(status: number, detail: unknown, fallback = "请求失败，请稍后重试") {
  return typeof detail === "string" && /[\u3400-\u9fff]/.test(detail)
    ? detail
    : statusMessages[status] ?? fallback;
}

export async function responseError(response: Response, fallback?: string) {
  const payload = await response.json().catch(() => null);
  return new Error(apiErrorMessage(response.status, payload?.detail, fallback));
}

export async function request<T>(
  url: string,
  method = "GET",
  body?: unknown,
  csrf?: string,
): Promise<T> {
  const response = await fetch(url, {
    method,
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      ...(csrf ? { "X-CSRF-Token": csrf } : {}),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const error = await responseError(response);
    if (response.status === 401)
      window.dispatchEvent(new Event("session-expired"));
    throw error;
  }
  return response.status === 204
    ? (undefined as T)
    : (response.json() as Promise<T>);
}
