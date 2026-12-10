"""Local summaries of authoritative results for the Agent workbenches."""

from aqp.agent_module_tools import SIMULATION_NOTICE, TOOL_LABELS

SIMULATION_TOOLS = {
    "student_portrait_evaluation", "institute_evaluation_overview", "group_profile_evaluation", "triclass_model_summary",
}


def module_answer(tool, data):
    if data.get("needs_student_number"):
        return data["notice"]
    lines = [TOOL_LABELS[tool]]
    if tool == "student_portrait_evaluation":
        lines.append(data["overall_verdict"]["summary_sentence"])
        lines.extend(f"• {item['headline']}" for item in data["modules"].values())
    elif tool == "institute_evaluation_overview":
        for stage in data["stages"]:
            tiers = "、".join(f"{tier['tier']} {tier['numerator']}/{tier['denominator']} 人" for tier in stage["tier_distribution"])
            lines.append(f"{stage['stage']}：{tiers}。")
    elif tool == "group_profile_evaluation":
        for group in data["items"]:
            ability = group["blind_ability"]
            line = f"{group['group_name']}：拔尖率 {group['top_rate']}%，均分 {group['mean_total_score'] or '—'}"
            if not ability.get("blind_restricted"):
                line += f"，盲审反推能力指数 {ability['ability_index']}（第 {ability['rank']}）"
            lines.append(line + "。")
    elif tool == "triclass_model_summary":
        model = data["model_meta"]
        if model:
            calibration = model.get("calibration") or {}
            accuracy = model["metrics"]["accuracy"]
            lines.append(f"生效版本 v{model['version']}，测试集准确率 {accuracy:.1%}，"
                         f"Brier {calibration.get('brier_score', '—')}，ECE {calibration.get('ece', '—')}。")
            lines.append(f"三方比对分歧 {data['summary']['disagreement_count']} 人。")
            if model["params_stale"]:
                lines.append("评价参数已变更，模型结果需重新验证。")
            for item in data.get("predictions", [])[:10]:
                probabilities = "、".join(f"{label} {value:.1%}" for label, value in item["probs"].items())
                lines.append(f"{item['research_id']}：{probabilities}，{item['three_way_status']}。")
        else:
            lines.append("当前授权范围内暂无生效的持久化模型。")
        lines.append(data["governance_notice"])
    elif tool == "student_process_attribution":
        lines.extend([f"风险等级：{data['risk_level']}。", *data["warnings"], *data["top_signals"]])
        lines.extend(f"{row['factor']}：{row['direction']}，加权分差 {row['weighted_delta']:+g}。"
                     for row in data["attributions"])
    elif tool == "thesis_blind_review_summary":
        lines.append(data["thesis_summary"])
        lines.extend(f"{item.get('name', '')} {item.get('score', '—')}" for item in data["thesis_items"])
    elif tool == "knowledge_base_search":
        for item in data["items"]:
            lines.append(f"《{item['doc_title']}》（版本 {item['version_label'] or '未标注'}）")
            lines.append(item["content"])
    elif tool == "journal_citation_lookup":
        lines.extend(f"{row['name']}：中科院分区 {row['cas_quartile'] or '—'}，CCF {row['ccf_rank'] or '—'}，"
                     f"IF {row['impact_factor'] or '—'}，重要度 {row['importance_points']}。"
                     for row in data["journals"])
        lines.extend(f"《{row['title']}》：引用 {row['citation_count']} 次（{row['citation_date']}）。"
                     for row in data["papers"])
    elif tool == "platform_params_and_quality":
        if params := data.get("params"):
            lines.append(f"参数版本 v{params['version']}，拔尖线 {params['top_threshold']}，预警线 {params['warning_threshold']}。")
            for stage, weights in params["weights"].items():
                labels = {"mentor_weight": "导师组实力", "progress_weight": "培养进展", "research_weight": "科研成果", "thesis_weight": "学位论文"}
                lines.append(stage + "：" + "、".join(f"{labels.get(key, key)} {value}%" for key, value in weights.items()) + "。")
        if report := data.get("completeness"):
            lines.append(f"数据导入完整性得分 {report['completeness_score']}。")
        if data.get("notice"):
            lines.append(data["notice"])
    if len(lines) == 1:
        lines.append("当前授权范围内没有匹配记录。")
    if tool in SIMULATION_TOOLS:
        lines.append(SIMULATION_NOTICE)
    return "\n".join(lines)

