import { test, expect } from "@playwright/test";

test("mixed student+mentor account keeps both workspaces", async ({
  page,
  browser,
}) => {
  await page.goto("/");
  await page
    .getByLabel("学号 / 工号 / 管理员账号", { exact: true })
    .fill("synthetic-admin");
  await page.getByLabel("密码", { exact: true }).fill("Synthetic-password-123!");
  await page.getByRole("button", { name: "登录平台" }).click();
  await expect(
    page.getByRole("heading", { level: 1, name: "拔尖人才评价" }),
  ).toBeVisible();

  const csrf = (await (await page.request.get("/api/me")).json()).csrf_token;
  const created = await page.request.post("/api/users", {
    headers: { "X-CSRF-Token": csrf },
    data: {
      username: "synthetic-dual",
      password: "Synthetic-dual-pass-123!",
      roles: ["student", "mentor"],
      request_id: "mixed-role-nav-0001",
    },
  });
  expect(created.ok(), await created.text()).toBeTruthy();

  await page.getByRole("button", { name: "多表向导式导入" }).click();
  await page.locator('input[type="file"]').setInputFiles({
    name: "account-conflict.csv", mimeType: "text/csv",
    buffer: Buffer.from("学号,姓名,学院,专业,层次,入学年份\nsynthetic-dual,合成学生,合成学院,合成专业,硕士,2025"),
  });
  await page.getByRole("button", { name: "上传并防重导入" }).click();
  await expect(page.getByText("账号同步存在冲突，请在审计查询中核对账号同步记录。")).toBeVisible();

  const dualContext = await browser.newContext();
  const dual = await dualContext.newPage();
  await dual.goto(page.url());
  await dual
    .getByLabel("学号 / 工号 / 管理员账号", { exact: true })
    .fill("synthetic-dual");
  await dual
    .getByLabel("密码", { exact: true })
    .fill("Synthetic-dual-pass-123!");
  await dual.getByRole("button", { name: "登录平台" }).click();

  // 学生侧与导师侧导航必须同时可见（混合角色合并，不再早退丢组）。
  await expect(
    dual.getByRole("button", { name: "我的培养档案" }),
  ).toBeVisible();
  await expect(dual.getByRole("button", { name: "学位论文质量" })).toBeVisible();
  await expect(
    dual.getByRole("button", { name: "课题组与学生报告" }),
  ).toBeVisible();
  await expect(dual.getByRole("button", { name: "培养事实反馈" })).toBeVisible();
  await expect(
    dual.getByText("后台台账与系统管理", { exact: true }),
  ).toHaveCount(0);

  await dual.getByRole("button", { name: "学位论文质量" }).click();
  await expect(
    dual.getByRole("heading", { level: 1, name: "学位论文质量" }),
  ).toBeVisible();
  await dual.getByRole("button", { name: "我的培养档案" }).click();
  await expect(
    dual.getByRole("heading", { level: 1, name: "我的培养档案" }),
  ).toBeVisible();

  await dual.route("**/api/feedback", route => route.fulfill({ status: 503 }));
  await dual.getByRole("button", { name: "培养事实反馈" }).click();
  await expect(dual.getByRole("alert")).toContainText("反馈加载失败");
  await expect(dual.getByText("暂无待处理反馈。")).toHaveCount(0);
  await dualContext.close();
});
