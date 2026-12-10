import { expect, test, type Page } from "@playwright/test";

const demoURL = "http://127.0.0.1:" + (Number(process.env.AQP_TEST_PORT || "8011") + 1);

async function login(page: Page) {
  await page.goto(demoURL);
  await page.getByLabel("学号 / 工号 / 管理员账号", { exact: true }).fill("synthetic-admin");
  await page.getByLabel("密码", { exact: true }).fill("Synthetic-password-123!");
  await page.getByRole("button", { name: "登录平台" }).click();
  await expect(page.getByRole("button", { name: "Agent 智能问答" })).toBeVisible();
}

test("answers all nine module questions over SSE and opens the returned group view", async ({ page }) => {
  test.setTimeout(90000);
  await login(page);
  const session = await (await page.request.get(demoURL + "/api/me")).json();
  const headers = { "X-CSRF-Token": session.csrf_token };
  const config = await (await page.request.get(demoURL + "/api/model/config")).json();
  const setup = await page.request.put(demoURL + "/api/model/config", {
    headers, data: {
      ...config, expected_version: config.version, enabled: true, approved: true,
      approval_reference: "隔离浏览器验收", allowed_purposes: ["agent"],
      model: "browser-test", endpoint: "http://127.0.0.1:9999/v1", key_env: "AQP_MODEL_KEY_BROWSER_TEST",
    },
  });
  expect(setup.ok(), await setup.text()).toBeTruthy();
  const trained = await page.request.post(demoURL + "/api/triclass/train", { headers, data: {} });
  expect(trained.ok(), await trained.text()).toBeTruthy();
  const predictions = (await trained.json()).predictions;
  const number = predictions.find((row: { stage: string }) => row.stage === "论文评阅期").student_number;
  await page.getByRole("button", { name: "Agent 智能问答" }).click();
  await expect(page.getByRole("button", { name: "目前系统多少学生？", exact: true })).toBeVisible();
  const questions = [
    ["查看学号 " + number + " 的多源画像", "student_portrait_evaluation", "学生画像评价"],
    ["研究院当前拔尖、普通和预警学生总体分布如何？", "institute_evaluation_overview", "研究院总体画像"],
    ["查看最新三分类模型的验证准确率、校准指标与三方分歧样本", "triclass_model_summary", "测试集准确率"],
    ["查看学号 " + number + " 的培养过程归因", "student_process_attribution", "风险等级"],
    ["查看学号 " + number + " 的学位论文盲审", "thesis_blind_review_summary", "学位论文盲审"],
    ["检索评价知识库中的拔尖学生识别与预警触发标准", "knowledge_base_search", "评价知识库"],
    ["查询期刊知识库中的 Nature", "journal_citation_lookup", "期刊知识库与论文引用"],
    ["检查数据导入完整性", "platform_params_and_quality", "数据导入完整性得分"],
    ["对比 6 个课题组的画像评价与盲审反推能力排行", "group_profile_evaluation", "课题组画像评价"],
  ];
  for (const [question, tool, answer] of questions) {
    const chip = page.getByRole("button", { name: question, exact: true });
    if (await chip.count()) await chip.click();
    else await page.getByLabel("问题", { exact: true }).fill(question);
    const pending = page.waitForResponse(response => response.url().endsWith("/api/agent/query/stream"));
    await page.getByRole("button", { name: "发送问题" }).click();
    const response = await pending;
    expect(response.ok(), await response.text()).toBeTruthy();
    expect(response.headers()["content-type"]).toContain("text/event-stream");
    const events = (await response.text()).split("\n").filter(line => line.startsWith("data:"))
      .map(line => JSON.parse(line.slice(5)));
    const result = events.at(-1).result;
    expect(result.plan.tool).toBe(tool);
    expect(result.answer).toContain(answer);
    const action = page.getByRole("button", { name: result.ui_actions[0].label, exact: true }).last();
    await expect(action).toBeVisible();
    if (tool === "student_portrait_evaluation") {
      await action.click();
      await expect(page.locator("#student-portrait-card").getByLabel("学生研究编号")).toHaveValue(
        String(result.tool_result.student.id),
      );
      await page.getByRole("button", { name: "Agent 智能问答" }).click();
    }
  }
  await page.getByRole("button", { name: "打开课题组画像评价", exact: true }).click();
  await expect(page.getByRole("table", { name: "课题组排行" })).toBeVisible();
});

