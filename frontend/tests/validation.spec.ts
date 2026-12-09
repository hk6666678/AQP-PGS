import { expect, test } from "@playwright/test";

test("login and Excel preflight errors appear before sending requests", async ({ page }) => {
  let logins = 0;
  let previews = 0;
  let rejectAtProxy = false;
  await page.route("**/api/login", route => { logins++; return route.continue(); });
  await page.route("**/api/imports/basic/preview", route => {
    previews++;
    if (rejectAtProxy) return route.fulfill({ status: 413, contentType: "text/html", body: "Payload Too Large" });
    return route.fulfill({ status: 422, json: { detail: [{ loc: ["body", "file"], msg: "Field required" }] } });
  });

  await page.goto("/");
  await page.getByRole("button", { name: "登录平台" }).click();
  await expect(page.getByRole("alert")).toContainText("请填写");
  expect(logins).toBe(0);
  await page.getByLabel("学号 / 工号 / 管理员账号").fill("synthetic-admin");
  await page.getByLabel("密码", { exact: true }).fill("Synthetic-password-123!");
  await page.getByRole("button", { name: "登录平台" }).click();
  await page.getByRole("button", { name: "基础导入与学生档案" }).click();
  await page.getByText("导入学生档案", { exact: true }).click();
  const preview = page.getByRole("button", { name: "上传并预览" });
  const file = page.getByLabel("基础信息 Excel");

  await preview.click();
  await expect(page.getByRole("alert")).toContainText("来源部门");
  await page.getByLabel("来源部门").fill("验收来源");
  await preview.click();
  await expect(page.getByRole("alert")).toContainText("基础信息 Excel");
  await file.setInputFiles({ name: "test.pdf", mimeType: "application/pdf", buffer: Buffer.from("test") });
  await preview.click();
  await expect(page.getByRole("alert")).toContainText("仅支持 .xlsx");
  await file.setInputFiles({ name: "large.xlsx", mimeType: "application/octet-stream", buffer: Buffer.alloc(8 * 1024 * 1024 + 1) });
  await preview.click();
  await expect(page.getByRole("alert")).toContainText("超过 8 MB");
  expect(previews).toBe(0);

  await file.setInputFiles({ name: "test.xlsx", mimeType: "application/octet-stream", buffer: Buffer.from("test") });
  await preview.click();
  await expect(page.getByRole("alert")).toContainText("提交内容未通过校验");
  expect(previews).toBe(1);
  rejectAtProxy = true;
  await preview.click();
  await expect(page.getByRole("alert")).toContainText("超过大小上限");
  expect(previews).toBe(2);
});

test("evaluation weights show the live difference and prevent an invalid save", async ({ page }) => {
  let writes = 0;
  await page.route("**/api/evaluation/params", route => {
    const response = {
      version: route.request().method() === "PUT" ? 2 : 1,
      weights: { "入学阶段": { mentor_weight: 25, progress_weight: 25, research_weight: 25, thesis_weight: 25 } },
      top_threshold: 80,
      warning_threshold: 60,
      default_weights: {},
      history: [],
    };
    if (route.request().method() === "PUT") writes++;
    return route.fulfill({ json: response });
  });
  await page.goto("/");
  await page.getByLabel("学号 / 工号 / 管理员账号").fill("synthetic-admin");
  await page.getByLabel("密码", { exact: true }).fill("Synthetic-password-123!");
  await page.getByRole("button", { name: "登录平台" }).click();
  await page.getByRole("button", { name: "评价参数设置", exact: true }).click();
  const field = page.getByLabel("导师组（%）");
  const save = page.getByRole("button", { name: "保存并立即生效" });
  await field.fill("24");
  await expect(page.getByText(/距 100% 还差 1 个百分点/)).toBeVisible();
  await expect(save).toBeDisabled();
  expect(writes).toBe(0);
  await field.fill("26");
  await expect(page.getByText(/超出 100% 共 1 个百分点/)).toBeVisible();
  await field.fill("25");
  await save.click();
  await expect(page.getByRole("status").filter({ hasText: "已保存" })).toBeVisible();
  expect(writes).toBe(1);
});

test("wizard reports partial success and zero writes on repeated upload", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("学号 / 工号 / 管理员账号").fill("synthetic-admin");
  await page.getByLabel("密码", { exact: true }).fill("Synthetic-password-123!");
  await page.getByRole("button", { name: "登录平台" }).click();
  await page.getByRole("button", { name: "多表向导式导入", exact: true }).click();
  const upload = page.getByRole("button", { name: "上传并防重导入" });
  const input = page.getByLabel("选择导入表格");
  const csv = {
    name: "students.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("学号,姓名\nVALIDATION-WIZARD-01,向导合成学生\nVALIDATION-WIZARD-02,\n"),
  };
  await input.setInputFiles(csv);
  await upload.click();
  await expect(page.getByRole("status").filter({ hasText: "成功导入 1 条，跳过 1 条" })).toBeVisible();
  await expect(page.getByText(/第 3 行.*缺少必填字段.*姓名/)).toBeVisible();
  await upload.click();
  await expect(page.getByRole("alert").filter({ hasText: "未导入任何新记录" })).toContainText("重复 1 条");
  await expect(page.getByRole("status").filter({ hasText: "成功导入" })).toHaveCount(0);
});
