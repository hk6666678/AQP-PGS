import { expect, test } from "@playwright/test";

test("student portrait precedes the overview and group members open their portrait", async ({ page }) => {
  const student = { id: 901, name: "画像合成学生", research_id: "R-PORTRAIT", total: 92, tier: "拔尖学生", candidate: true, warning: false };
  const dimMeans = { mentor_score: 90, course_mean: 92, progress_score: 88, research_score: 92, thesis_score: 94 };
  const dimItems = [
    { name: "导师组实力", score: 90, weight: 15, status: "已计分", basis: "模拟试算" },
    { name: "课程成绩与培养进展", score: 88, weight: 20, status: "已计分", basis: "模拟试算" },
    { name: "科研成果", score: 92, weight: 35, status: "已计分", basis: "模拟试算" },
    { name: "学位论文", score: 94, weight: 30, status: "已计分", basis: "模拟试算" },
  ];
  const ratio = { numerator: 1, denominator: 1 };
  const empty = { numerator: 0, denominator: 1 };

  // The backend suite covers live aggregation. These response fixtures isolate the UI
  // from the shared browser server's imported student data and grants.
  await page.route("**/api/students?**", route => route.fulfill({
    json: { items: [student], total: 1, filters: { majors: [], levels: [] } },
  }));
  await page.route("**/api/evaluation/institute-profile?**", route => route.fulfill({
    json: { scope: "evaluated", cycle: "模拟周期", stages: [{
      stage: "论文评阅期", due: 1, evaluated: ratio, pending: empty, missing_materials: 0,
      candidate: ratio, warning: empty, overlap: empty, overlap_students: [],
      tier_students: [student], score_distribution: [{ ...ratio, score: 92 }],
    }] },
  }));
  await page.route("**/api/students/901/stage-evaluation", route => route.fulfill({
    json: {
      cycle: "模拟周期", stage: "论文评阅期", cutoff: "2025-06-30", rule_version: 1, total: 92,
      items: dimItems, research_restricted: [], research_scores: [], research_version: null,
      thesis_status: "本阶段不适用", thesis_items: [], candidate_models: [], warning_nodes: [],
      review_history: [], review_comparison: { status: "暂无" }, publication_history: [], publication_missing_rules: [],
    },
  }));
  await page.route("**/api/process-insights/students/901?include_attribution=false", route => route.fulfill({
    json: { timeline: [{ date: "2024-09-01", type: "入学建档", title: "已建档", status: "ok" }], warnings: [], top_signals: [] },
  }));
  await page.route("**/api/evaluation/students/901/multi-source", route => route.fulfill({
    json: {
      overall_verdict: { rule_tier: "拔尖学生", total_score: 92, three_way_consistency: "三方一致",
        evidence_coverage: { ready: 7, total: 7 }, caliber_notice: "模拟口径" },
      modules: Object.fromEntries(["courses", "milestones", "research", "thesis", "mentor_group", "process_monitoring", "triclass_inference"]
        .map(key => [key, { status: "ok", headline: "证据已汇总", badge_tone: "ok", metrics: key === "mentor_group" ? { group_id: 51 } : {} }])),
    },
  }));
  await page.route("**/api/evaluation/group-profile?**", route => route.fulfill({
    json: {
      scope_notice: "按授权范围汇总", institute_benchmark: { dim_means: dimMeans, top_rate: 100 },
      summary: { group_count: 1, total_students: 1, evaluated_students: 1, highest_ability_group: "合成研究组", attention_group_count: 0 },
      items: [{
        group_id: 51, group_name: "合成研究组", college: "合成学院", major: "合成专业", mentors: [],
        student_count: 1, evaluated_count: 1, mean_total_score: 92, top_rate: 100, group_tier_label: "卓越拔尖培育组",
        dim_means: dimMeans, tier_counts: { top: 1, normal: 0, warning: 0, pending: 0 },
        blind_ability: { ability_index: 90, mean_blind_score: 92, reviewed_count: 1, potential_tag: "高发展潜力导师组" },
        research_summary: { avg_research_score: 92, per_capita_top_journal: 1, avg_citations: 12, restricted_categories: [] },
        process_risk: { overdue_student_count: 0, risk_high_count: 0, risk_medium_count: 0 },
        triclass_distribution: { model_available: true, counts: { 拔尖学生: 1 }, disagreement_count: 0 },
        students: [{ ...student, student_id: student.id, stage: "论文评阅期", risk_level: "正常", triclass_label: "拔尖学生" }],
      }],
    },
  }));

  await page.goto("/");
  await page.getByLabel("学号 / 工号 / 管理员账号", { exact: true }).fill("synthetic-admin");
  await page.getByLabel("密码", { exact: true }).fill("Synthetic-password-123!");
  await page.getByRole("button", { name: "登录平台" }).click();
  const portrait = page.locator("#student-portrait-card");
  const overview = page.getByRole("region", { name: "研究院总体画像" });
  await expect(overview).toBeVisible();
  expect((await portrait.boundingBox())!.y).toBeLessThan((await overview.boundingBox())!.y);
  await page.getByRole("button", { name: "拔尖代表 · 画像合成学生" }).click();
  await expect(page.locator("[data-portrait-module]")).toHaveCount(7);
  await expect(page.getByLabel("三方一致性")).toHaveText("三方一致");
  await expect(page.getByText("已建档", { exact: true })).toBeVisible();

  await page.setViewportSize({ width: 375, height: 812 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(375);
  await page.getByRole("button", { name: "查看课题组画像 →" }).click();
  await expect(page.getByRole("table", { name: "课题组排行" })).toBeVisible();
  await expect(page.getByRole("img", { name: "课题组五维能力对比雷达图" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(375);

  await page.getByRole("table", { name: "组内学生拔尖评价清单" }).getByRole("button", { name: student.name }).click();
  await expect(page.getByLabel("学生研究编号", { exact: true })).toHaveValue(String(student.id));
  await expect(page.locator("[data-portrait-module]")).toHaveCount(7);
});
