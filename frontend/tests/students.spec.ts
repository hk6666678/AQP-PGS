import { execFileSync } from "node:child_process";
import { test, expect } from "@playwright/test";
test("basic Excel preview then confirmed archive", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("学号 / 工号 / 管理员账号", { exact: true }).fill("synthetic-admin");
  await page
    .getByLabel("密码", { exact: true })
    .fill("Synthetic-password-123!");
  await page.getByRole("button", { name: "登录平台" }).click();
  await page.getByRole("button", { name: "Agent 智能问答" }).click(); await expect(page.getByRole("heading", { name: "Agent 智能问答" })).toBeVisible();
  const session = await (await page.request.get("/api/me")).json();
  const grants = ["maintain", "view", "identity"].map((operation) => ({
    category: "basic",
    operation,
    college: "合成学院",
    major: "合成专业",
  }));
  const given = await page.request.put(`/api/users/${session.user.id}/grants`, {
    headers: { "X-CSRF-Token": session.csrf_token },
    data: {
      expected_version: session.user.version,
      request_id: crypto.randomUUID(),
      grants,
    },
  });
  expect(given.status()).toBe(200);
  const template = await page.request.get("/api/templates/basic?sample=true");
  expect(template.status()).toBe(200);
  await page.getByRole("button", { name: "基础导入与学生档案" }).click();
  await page.getByText("筛选学生", { exact: true }).click();
  const majorFilter = page.getByLabel("专业筛选", { exact: true });
  expect(await majorFilter.locator("option").allTextContents()).toContain("计算机科学与技术");
  const yearFilter = page.getByLabel("入学年份筛选", { exact: true });
  const currentYear = await page.evaluate(() => new Date().getFullYear());
  expect(await yearFilter.locator("option").allTextContents()).toEqual([
    "全部年份",
    ...Array.from({ length: 10 }, (_, i) => String(currentYear - i)),
  ]);
  await page.getByText("导入学生档案", { exact: true }).click();
  await page.getByLabel("来源部门").fill("合成数据源");
  const excel = {
    name: "synthetic-basic.xlsx",
    mimeType:
      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    buffer: execFileSync(
      "../.venv/Scripts/python.exe",
      [
        "-c",
        "import sys,io;from openpyxl import load_workbook;w=load_workbook(io.BytesIO(sys.stdin.buffer.read()));w.active.cell(2,1,'学生编号');w.active.cell(3,1,'SYN-STUDENTS-ARCHIVE-ONLY');w.active.cell(3,2,'档案专项合成学生');o=io.BytesIO();w.save(o);sys.stdout.buffer.write(o.getvalue())",
      ],
      {
        input: await template.body(),
        env: { ...process.env, PYTHONUTF8: "1" },
      },
    ),
  };
  await page.getByLabel("基础信息 Excel").setInputFiles(excel);
  await page.getByRole("button", { name: "上传并预览" }).click();
  await expect(page.getByText("列名映射 · 学生编号 → 学号")).toBeVisible();
  await expect(page.getByText("可导入 1 条 / 校验未通过 1 条")).toBeVisible();
  await page.getByRole("button", { name: "确认导入有效行" }).click();
  await expect(page.getByRole("status").filter({ hasText: "成功导入 1 条，跳过 1 条" })).toBeVisible();
  await page.getByText("导入学生档案", { exact: true }).click();
  await page.getByLabel("基础信息 Excel").setInputFiles(excel);
  await page.getByRole("button", { name: "上传并预览" }).click();
  await expect(page.getByText("本次文件无新增有效数据，已拦截导入。")).toBeVisible();
  await expect(page.getByRole("button", { name: "确认导入有效行" })).toBeDisabled();
  await page.getByLabel("专业筛选", { exact: true }).selectOption("合成专业");
  await page.getByLabel("入学年份筛选", { exact: true }).selectOption("2025");
  await page.getByLabel("培养层次筛选", { exact: true }).selectOption("硕士");
  await page.getByRole("button", { name: "查询学生档案" }).click();
  await expect(
    page.getByRole("button", { name: "查看来源" }).first(),
  ).toBeVisible();
  await page.getByRole("row", { name: /档案专项合成学生/ }).getByRole("button", { name: "查看来源" }).click();
  await page.getByText("来源与原始依据", { exact: true }).click();
  await expect(page.getByText("原始导入内容", { exact: true })).toBeVisible();

  // Simulate a row becoming a duplicate between preview and confirmation.
  const rows = [{ id: 1, row_number: 3, sheet: "基础信息", state: "ready", error: "", data: {} }];
  await page.route("**/api/imports/basic/preview", route => route.fulfill({
    json: { id: 999, total: 1, confirmed: false, counts: { ready: 1 }, rows },
  }));
  await page.route("**/api/imports/999/confirm", route => route.fulfill({
    json: {
      id: 999, total: 1, confirmed: true, counts: { duplicate: 1 },
      rows: [{ ...rows[0], state: "duplicate" }],
    },
  }));
  await page.getByRole("button", { name: "上传并预览" }).click();
  const confirm = page.getByRole("button", { name: "确认导入有效行" });
  await confirm.click();
  await expect(page.getByRole("alert").filter({ hasText: "未导入任何新记录" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "批次 999 · 共 1 行" })).toBeVisible();
  await expect(confirm).toBeDisabled();
});

test("student page requests retain the submitted search and reset offset on resize", async ({ page }) => {
  await page.route(/\/api\/students\?/, route => {
    const query = new URL(route.request().url()).searchParams;
    const offset = Number(query.get("offset"));
    const limit = Number(query.get("limit"));
    const total = query.get("q") === "合成" ? 23 : 41;
    const items = Array.from({ length: Math.min(limit, total - offset) }, (_, i) => ({
      id: offset + i + 1, research_id: `R-${offset + i + 1}`, data: {},
    }));
    return route.fulfill({ json: { items, total, filters: { majors: [], levels: [] } } });
  });
  await page.goto("/");
  await page.getByLabel("学号 / 工号 / 管理员账号", { exact: true }).fill("synthetic-admin");
  await page.getByLabel("密码", { exact: true }).fill("Synthetic-password-123!");
  await page.getByRole("button", { name: "登录平台" }).click();
  await page.getByRole("button", { name: "基础导入与学生档案" }).click();
  const pager = page.getByRole("navigation", { name: "学生档案分页" });
  await expect(pager).toContainText("共 41 条 · 第 1 / 5 页");
  await pager.getByRole("button", { name: "下一页" }).click();
  await expect(page.locator(".student-roster tbody tr").first()).toContainText("R-11");
  await page.getByLabel("查找学生档案").fill("合成");
  await page.getByRole("button", { name: "查找学生" }).click();
  await expect(pager).toContainText("共 23 条 · 第 1 / 3 页");
  await pager.getByRole("button", { name: "第 3 页" }).click();
  await expect(page.locator(".student-roster tbody tr")).toHaveCount(3);
  await pager.getByLabel("每页条数").selectOption("50");
  await expect(page.locator(".student-roster tbody tr")).toHaveCount(23);
  await expect(pager).toContainText("共 23 条 · 第 1 / 1 页");
});
