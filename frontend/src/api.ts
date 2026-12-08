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
    let message = "请求失败，请稍后重试";
    try {
      const error = await response.json();
      message =
        typeof error.detail === "string"
          ? error.detail
          : "提交内容未通过校验，请检查输入";
    } catch {
      /* Non-JSON failures use the default message. */
    }
    if (response.status === 401)
      window.dispatchEvent(new Event("session-expired"));
    throw new Error(message);
  }
  return response.status === 204
    ? (undefined as T)
    : (response.json() as Promise<T>);
}
