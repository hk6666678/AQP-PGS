import { expect, test, type Page } from "@playwright/test";

const demoURL = "http://127.0.0.1:" + (Number(process.env.AQP_TEST_PORT || "8011") + 1);

async function login(page: Page) {
  await page.goto(demoURL);
  await page.getByLabel("学号 / 工号 / 管理员账号", { exact: true }).fill("synthetic-admin");
  await page.getByLabel("密码", { exact: true }).fill("Synthetic-password-123!");
  await page.getByRole("button", { name: "登录平台" }).click();
  await expect(page.getByRole("button", { name: "Agent 智能问答" })).toBeVisible();
}

test("persists a model, switches stages, filters inference and opens the student portrait", async ({ page }, testInfo) => {
  await login(page);
  await page.evaluate(() => { location.hash = "triclass"; });
  const workflow = page.getByRole("tablist", { name: "三分类模型三阶段" });
  await expect(workflow.getByRole("tab", { name: "① 模型训练" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("img", { name: /概率校准可靠性曲线图/ })).toBeVisible();
  await page.getByRole("radio", { name: "三分类浅层决策树" }).check();
  const treeSaved = page.waitForResponse(response => response.url().endsWith("/api/triclass/train") && response.request().postDataJSON().persist);
  await page.getByRole("button", { name: "训练并保存模型版本" }).click();
  const tree = await (await treeSaved).json();
  await expect(page.getByText(new RegExp("当前生效模型 v" + tree.version))).toContainText("浅层决策树");
  await page.reload();
  await expect(page.getByText(new RegExp("当前生效模型 v" + tree.version))).toContainText("浅层决策树");
  await page.getByRole("radio", { name: "Softmax 逻辑回归" }).check();
  const saved = page.waitForResponse(response => response.url().endsWith("/api/triclass/train") && response.request().postDataJSON().persist);
  await page.getByRole("button", { name: "训练并保存模型版本" }).click();
  const savedResponse = await saved;
  expect(savedResponse.ok(), await savedResponse.text()).toBeTruthy();
  const model = await savedResponse.json();
  await expect(page.getByText(new RegExp("当前生效模型 v" + model.version))).toBeVisible();
  const history = page.getByRole("row").filter({ hasText: "三分类浅层决策树" });
  await history.getByRole("button", { name: "切换为生效模型" }).click();
  await expect(page.getByText(new RegExp("当前生效模型 v" + tree.version))).toContainText("浅层决策树");
  await page.getByRole("row").filter({ has: page.getByRole("rowheader", { name: "v" + model.version, exact: true }) }).getByRole("button", { name: "切换为生效模型" }).click();
  await expect(page.getByText(new RegExp("当前生效模型 v" + model.version))).toContainText("Softmax");
  await page.getByRole("button", { name: "进入验证测试", exact: true }).click();
  await expect(page.getByRole("heading", { name: /3×3 混淆矩阵/ })).toBeVisible();
  await expect(page.getByText("逐组留出整组学生", { exact: false })).toBeVisible();
  const markdown = page.waitForEvent("download");
  await page.getByRole("button", { name: "导出科研验证报告（Markdown）" }).click();
  expect((await markdown).suggestedFilename()).toMatch(/\.md$/);
  await page.screenshot({ path: testInfo.outputPath("triclass-validation.png") });
  await page.getByRole("button", { name: /进入阶段 3/ }).click();
  await expect(page).toHaveURL(/#\/triclass\/analyze$/);
  await page.reload();
  await expect(workflow.getByRole("tab", { name: "③ 使用分析" })).toHaveAttribute("aria-selected", "true");
  const disagreementFilter = page.getByRole("checkbox", { name: "仅看分歧样本" });
  await disagreementFilter.check();
  await expect(page.locator("tbody tr:not(.is-disagreement)")).toHaveCount(0);
  await disagreementFilter.uncheck();
  const row = model.predictions[0];
  await page.getByLabel("姓名、学号或研究编号").fill(row.student_number);
  await expect(page.getByRole("row").filter({ hasText: row.student_number })).toHaveCount(1);
  await page.getByRole("button", { name: "查看归因", exact: true }).click();
  const explanation = page.getByRole("region", { name: "单生预测与特征归因" });
  await expect(explanation.getByRole("heading", { name: "Softmax 五维贡献" })).toBeVisible();
  await expect(explanation.locator("meter")).toHaveCount(3);
  await expect(explanation.locator(".cw-imp-row")).toHaveCount(5);
  const excel = page.getByRole("link", { name: "导出三方比对表（Excel）" });
  await expect(excel).toHaveAttribute("href", "/api/triclass/export.xlsx?model_id=" + model.model_id);
  expect((await page.request.get((await excel.getAttribute("href"))!.replace(/^\//, demoURL + "/"))).ok()).toBeTruthy();
  await page.getByRole("row").filter({ hasText: row.student_number }).getByRole("button", { name: row.name, exact: true }).click();
  await expect(page.locator("#student-portrait-card").getByLabel("学生研究编号")).toHaveValue(String(row.student_id));
});
