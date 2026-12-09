import { test, expect } from "@playwright/test";
test("personal account lifecycle through the browser", async ({
  page,
  browser,
}) => {
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "登录工作平台" }),
  ).toBeVisible();
  await page.screenshot({ path: "test-results/login.png", fullPage: true });
  await page.getByLabel("学号 / 工号 / 管理员账号", { exact: true }).fill("synthetic-admin");
  await page
    .getByLabel("密码", { exact: true })
    .fill("Synthetic-password-123!");
  await page.getByRole("button", { name: "登录平台" }).click();
  await page.getByRole("button", { name: "个人账号管理" }).click();
  const pager = page.getByRole("navigation", { name: "账号列表分页" });
  await expect(pager.getByLabel("每页条数")).toHaveValue("10");
  await expect(pager.getByRole("button", { name: "上一页" })).toBeDisabled();
  await page.getByLabel("新账号用户名").fill("synthetic-member");
  await page.getByLabel("初始密码").fill("Synthetic-member-password!");
  await page.getByLabel("账号权限").selectOption("ordinary");
  await page.getByLabel("所属学院", { exact: true }).selectOption("合成试用学院");
  await page.getByRole("button", { name: "创建账号" }).click();
  const row = page
    .getByRole("row")
    .filter({ has: page.getByText("synthetic-member", { exact: true }) });
  await expect(row).toBeVisible();
  await expect(row.getByText("普通", { exact: true })).toBeVisible();
  await expect(row.getByText("合成试用学院", { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 1280, height: 1000 });
  await page.screenshot({ path: "test-results/accounts.png" });
  await row.getByRole("button", { name: "更改权限" }).click();
  await expect(page.getByLabel("所属学院", { exact: true })).toHaveValue("合成试用学院");
  await page.getByLabel("所属学院", { exact: true }).selectOption("计算机科学与技术学院（软件学院）", { timeout: 2000 });
  await page.getByLabel("账号权限").selectOption("full");
  await page.getByRole("button", { name: "保存权限" }).click();
  await expect(row.getByText("全权限", { exact: true })).toBeVisible();
  await expect(row.getByText("计算机科学与技术学院（软件学院）", { exact: true })).toBeVisible();
  await row.getByRole("button", { name: "更改权限" }).click();
  await page.getByLabel("操作范围").selectOption("school");
  await expect(page.getByLabel("所属学院", { exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "保存权限" }).click();
  await expect(row.getByText("全校", { exact: true })).toBeVisible();
  await row.getByRole("button", { name: "更改权限" }).click();
  await page.getByLabel("账号权限").selectOption("ordinary");
  await page.getByRole("button", { name: "保存权限" }).click();
  await expect(row.getByText("普通", { exact: true })).toBeVisible();
  await expect(row.getByText("全校", { exact: true })).toBeVisible();
  const memberContext = await browser.newContext();
  const member = await memberContext.newPage();
  await member.goto(page.url());
  await member.getByLabel("学号 / 工号 / 管理员账号", { exact: true }).fill("synthetic-member");
  await member
    .getByLabel("密码", { exact: true })
    .fill("Synthetic-member-password!");
  await member.getByRole("button", { name: "登录平台" }).click();
  await expect(
    member.getByTitle("全校查看和分析"),
  ).toBeVisible();
  await expect(
    member.getByRole("button", { name: "个人账号管理" }),
  ).toHaveCount(0);
  page.on("dialog", (dialog) => void dialog.accept());
  await row.getByRole("button", { name: "停用" }).click();
  await expect(row.getByText("已停用", { exact: true })).toBeVisible();
  await member.reload();
  await expect(
    member.getByRole("heading", { name: "登录工作平台" }),
  ).toBeVisible();
  await memberContext.close();
  await page.getByRole("button", { name: "退出登录" }).click();
  await expect(
    page.getByRole("heading", { name: "登录工作平台" }),
  ).toBeVisible();
});

test("45 accounts paginate, stay compact and return to page one on filtering", async ({ page }) => {
  const users = Array.from({ length: 45 }, (_, i) => ({
    id: i + 100, username: `roster-${i + 1}`, active: i % 2 === 0, version: 1,
    roles: [i < 20 ? "mentor" : "student"], business_permissions: [],
  }));
  await page.route("**/api/users", route => route.fulfill({ json: users }));
  await page.goto("/");
  await page.getByLabel("学号 / 工号 / 管理员账号", { exact: true }).fill("synthetic-admin");
  await page.getByLabel("密码", { exact: true }).fill("Synthetic-password-123!");
  await page.getByRole("button", { name: "登录平台" }).click();
  await page.getByRole("button", { name: "个人账号管理" }).click();
  const pager = page.getByRole("navigation", { name: "账号列表分页" });
  const rows = page.locator(".accounts-table tbody tr");
  await expect(rows).toHaveCount(10);
  const height = await rows.first().evaluate(row => row.getBoundingClientRect().height);
  expect(height).toBeLessThan(55);
  await pager.getByRole("button", { name: "第 5 页" }).click();
  await expect(rows).toHaveCount(5);
  await pager.getByLabel("每页条数").selectOption("20");
  await expect(rows).toHaveCount(20);
  await pager.getByRole("button", { name: "下一页" }).click();
  await page.getByRole("button", { name: "导师（20）" }).click();
  await expect(pager).toContainText("共 20 条 · 第 1 / 1 页");
  await page.getByLabel("账号状态").selectOption("已停用");
  await expect(rows).toHaveCount(10);
  await page.getByLabel("搜索用户名").fill("roster-20");
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("roster-20");
});
