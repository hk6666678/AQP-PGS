import { expect, test } from "@playwright/test";

test("cultivation factors runs directly and displays statistical results", async ({ page }) => {
  // 页面挂载时会按首条学生数据自动预填并直接运行一次；
  // 记录全部请求，断言手工触发的最后一次分析携带表单筛选值。
  const requests: Record<string, string>[] = [];
  await page.route("**/api/cultivation/factors?*", (route) => {
    requests.push(Object.fromEntries(new URL(route.request().url()).searchParams));
    return route.fulfill({ json: {
      sample_size: 10, excluded: 2,
      factors: [{ factor: "选题成绩", coefficient: 0.3, interval: [0.1, 0.5], p_value: 0.02 }],
    }});
  });
  let releaseRoster!: () => void;
  const rosterGate = new Promise<void>(resolve => { releaseRoster = resolve; });
  await page.route("**/api/students?include_filters=true&limit=1", async route => {
    await rosterGate;
    await route.fulfill({ json: {
      items: [{ data: { 所属学院: "合成学院", 专业: "另一个专业", 入学年份: "2025" } }],
      filters: { majors: ["另一个专业"] },
    } });
  });
  await page.goto("/");
  await page.getByLabel("学号 / 工号 / 管理员账号", { exact: true }).fill("synthetic-admin");
  await page.getByLabel("密码", { exact: true }).fill("Synthetic-password-123!");
  await page.getByRole("button", { name: "登录平台" }).click();
  await page.getByRole("button", { name: "培养影响因素", exact: true }).click();
  await page.getByLabel("学院", { exact: true }).selectOption("合成试用学院");
  await page.getByLabel("专业", { exact: true }).fill("合成专业");
  await page.getByLabel("入学年份", { exact: true }).fill("2024");
  releaseRoster();
  await expect(page.locator("#factors-major-list option")).toHaveAttribute("value", "另一个专业");
  await page.getByRole("button", { name: "分析影响因素" }).click();
  await expect(page.getByText("完整样本 10 人 · 排除 2 人")).toBeVisible();
  expect(requests.at(-1)).toEqual({
    college: "合成试用学院", major: "合成专业", entry_year: "2024",
  });
  await expect(page.getByRole("row", { name: /选题成绩 0.300 0.100 至 0.500/ })).toBeVisible();
});
