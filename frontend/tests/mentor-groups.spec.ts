import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { test, expect } from "@playwright/test";
test("mentor directories relationships facts and revocation", async ({
  page,
}) => {
  test.setTimeout(90000);
  await page.goto("/");
  await page.getByLabel("学号 / 工号 / 管理员账号", { exact: true }).fill("synthetic-admin");
  await page
    .getByLabel("密码", { exact: true })
    .fill("Synthetic-password-123!");
  await page.getByRole("button", { name: "登录平台" }).click();
  await page.getByRole("button", { name: "Agent 智能问答" }).click(); await expect(page.getByRole("heading", { name: "Agent 智能问答" })).toBeVisible();
  const session = await (await page.request.get("/api/me")).json();
  const headers = { "X-CSRF-Token": session.csrf_token };
  const grants = ["basic", "mentor_groups"].flatMap((category) =>
    ["maintain", "view", "identity", "analyze"].map((operation) => ({
      category,
      operation,
      college: "合成学院",
      major: "合成专业",
    })),
  );
  expect(
    (
      await page.request.put(`/api/users/${session.user.id}/grants`, {
        headers,
        data: {
          expected_version: session.user.version,
          request_id: crypto.randomUUID(),
          grants,
        },
      })
    ).status(),
  ).toBe(200);
  const batch = await (
    await page.request.post("/api/imports/basic/preview", {
      headers,
      multipart: {
        source_department: "Synthetic",
        file: {
          name: "synthetic.xlsx",
          mimeType:
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
          buffer: Buffer.from(
            readFileSync("tests/basic-synthetic.base64", "utf8"),
            "base64",
          ),
        },
      },
    })
  ).json();
  expect(
    (
      await page.request.post(`/api/imports/${batch.id}/confirm`, { headers })
    ).status(),
  ).toBe(200);
  const student = (await (await page.request.get("/api/students")).json())
    .items[0];
  await page.getByRole("button", { name: "导师与课题组数据", exact: true }).click();
  await expect(page.getByRole("heading", { name: "师生指导关系明细" })).toBeVisible();
  await page.getByRole("tab", { name: "导师与课题组名录" }).click();
  for (const [kind, number, name] of [
    ["mentors", "SYN-MENTOR-1", "合成导师"],
    ["groups", "SYN-GROUP-1", "合成课题组"],
  ]) {
    await page.getByRole("button", { name: kind === "mentors" ? "导师名录" : "课题组名录", exact: true }).click();
    await page.getByLabel("编号", { exact: true }).fill(number);
    await page.getByLabel("名称", { exact: true }).fill(name);
    await page.getByLabel("所属学院", { exact: true }).selectOption("__other_college__");
    await page.getByLabel("其他学院名称", { exact: true }).fill("合成学院");
    await page.getByLabel("专业", { exact: true }).fill("合成专业");
    await page.getByRole("button", { name: "保存名录", exact: true }).click();
    await expect(page.getByRole("status")).toContainText("名录已保存");
  }
  await page.getByRole("tab", { name: "师生关系与图谱" }).click();
  await page.getByRole("button", { name: "手动绑定师生关系" }).click();
  await expect(page.getByLabel("手动绑定或变更师生关系")).toBeFocused();
  await page
    .getByRole("combobox", { name: "学生", exact: true })
    .selectOption(String(student.id));
  await page
    .getByRole("combobox", { name: "导师", exact: true })
    .selectOption({ label: "合成导师" });
  await page
    .getByRole("combobox", { name: "课题组", exact: true })
    .selectOption({ label: "合成课题组" });
  await page.getByLabel("开始日期", { exact: true }).fill("2025-09-01");
  await page.getByLabel("来源部门", { exact: true }).fill("合成培养办");
  await page
    .getByLabel("登记或变更依据", { exact: true })
    .fill("Synthetic initial relationship");
  await page.getByRole("button", { name: "保存指导关系", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("关系已保存");
  await page
    .getByRole("heading", { name: "数据概览", level: 2 })
    .scrollIntoViewIfNeeded();
  await page.screenshot({ path: "test-results/mentor-groups-directory.png" });
  await page
    .getByRole("heading", { name: "师生指导关系明细" })
    .scrollIntoViewIfNeeded();
  await page.screenshot({ path: "test-results/mentor-groups-relations.png" });
  await page.getByRole("button", { name: /关系历史 \d+/ }).click();
  await expect(
    page.getByRole("heading", { name: "关系版本历史" }),
  ).toBeVisible();
  await expect(page.getByRole("img", { name: "课题组归属图谱" })).toBeVisible();
  await expect(page.getByText("有效指导关系", { exact: true }).locator("..")).toContainText("1");
  await page.getByRole("tab", { name: "指导效能与成长分析" }).click();
  await page.getByLabel("统计日期", { exact: true }).fill("2026-01-01");
  await page.getByRole("button", { name: "查询指导统计", exact: true }).click();
  await expect(page.getByLabel("指导统计结果")).toContainText("去重学生数：1");
  await page
    .getByRole("button", { name: "科研论文查看明细", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "科研论文事实证据" }),
  ).toBeVisible();
  await page.screenshot({
    path: "test-results/mentor-groups-facts.png",
    fullPage: true,
  });
  await page.getByRole("tab", { name: "批量导入" }).click();
  const importPanel = page.getByRole("tabpanel", { name: "批量导入" });
  await expect(importPanel.locator('input[type="file"]')).toHaveCount(1);
  const relationFile = {
    name: "02_导师与课题组关系导入.xlsx",
    mimeType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    buffer: execFileSync("../.venv/Scripts/python.exe", ["-c", [
      "import sys, io",
      "from openpyxl import Workbook",
      "w = Workbook(); s = w.active",
      "s.append(['AQP-PGS', 'mentor_groups', 'relations', '1'])",
      "s.append(['学号', '导师业务编号', '课题组编号', '开始日期', '结束日期', '来源部门', '说明'])",
      "s.append([sys.argv[1], 'SYN-MENTOR-1', 'SYN-GROUP-1', '2025-01-01', '2025-08-31', '合成培养办', '补录历史关系'])",
      "b = io.BytesIO(); w.save(b); sys.stdout.buffer.write(b.getvalue())",
    ].join("\n"), student.data["学号"]], { env: { ...process.env, PYTHONUTF8: "1" } }),
  };
  await importPanel.getByRole("button", { name: /^① 导师名录导入/ }).click();
  await importPanel.getByLabel("来源部门").fill("合成培养办");
  await importPanel.getByLabel("导师名录 Excel").setInputFiles(relationFile);
  await importPanel.getByRole("button", { name: "预览导师名录导入" }).click();
  await expect(page.getByRole("alert")).toContainText("无法按「导师名录」读取此文件");
  await expect(importPanel.getByRole("button", { name: "确认导入" })).toHaveCount(0);

  const relationType = importPanel.getByRole("button", { name: /^③ 学生指导关系导入/ });
  await relationType.click();
  await expect(relationType).toHaveAttribute("aria-pressed", "true");
  await expect(importPanel.getByRole("link", { name: "下载学生指导关系模板" })).toHaveAttribute("href", "/api/mentor-groups/templates/relations");
  const relationInput = importPanel.getByLabel("学生指导关系 Excel");
  await expect(relationInput).toHaveValue("");
  await importPanel.getByLabel("来源部门").fill("合成培养办");
  await relationInput.setInputFiles(relationFile);
  await importPanel.getByRole("button", { name: "预览学生指导关系导入" }).click();
  await expect(importPanel.getByLabel("导入预览")).toContainText("可写入 1 行");
  await page.screenshot({ path: "test-results/mentor-groups-import.png" });
  await importPanel.getByRole("button", { name: "确认导入" }).click();
  await expect(importPanel.getByRole("status")).toContainText("成功导入 1 条");
  await importPanel.getByRole("button", { name: "预览学生指导关系导入" }).click();
  await expect(page.getByRole("alert")).toContainText("整批未写入");
  await expect(importPanel.getByRole("button", { name: "确认导入" })).toHaveCount(0);
  await page.getByRole("tab", { name: "师生关系与图谱" }).click();
  await expect(page.getByRole("button", { name: /关系历史 \d+/ })).toHaveCount(2);

  const current = await (
    await page.request.get(`/api/users/${session.user.id}/grants`)
  ).json();
  expect(
    (
      await page.request.put(`/api/users/${session.user.id}/grants`, {
        headers,
        data: {
          expected_version: current.version,
          request_id: crypto.randomUUID(),
          grants: [],
        },
      })
    ).status(),
  ).toBe(200);
  await page
    .getByRole("button", { name: "刷新", exact: true })
    .click();
  await expect(page.getByRole("button", { name: /关系历史 \d+/ })).toHaveCount(
    0,
  );
  await expect(page.getByRole("tab", { name: "批量导入" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "保存指导关系" })).toHaveCount(0);
  await page.getByRole("tab", { name: "指导效能与成长分析" }).click();
  await page.getByRole("button", { name: "查询指导统计", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("指导关系统计需要查看和分析权限");
  await expect(page.getByLabel("指导统计结果")).toHaveCount(0);
});

