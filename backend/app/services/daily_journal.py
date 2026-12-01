"""发掘日志领域服务。

日志只记工作内容，测绘点的情况单独以结构化的「测绘点情况」登记，
三种写入值严格区分，不允许写成同一个值：

- 未测：计划测绘但没有完成，必须填写缺测原因，可据此生成补测单；
- 无发现：探方无发现，本身不是缺测，不允许生成补测任务；
- 未填：日志尚未核实该点，信息不足，不允许自动追加任何测绘结果。

日志修订采用版本留痕：每次修订把上一版整体压入 history，
后续审阅可以追查当时的缺测原因，而不是被新值覆盖。
"""
from __future__ import annotations

import copy
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 测绘点三态：三个独立取值，任何写入都必须精确命中其中之一，
# 不允许用空白串、别名或同一个兜底值混写。
POINT_UNMEASURED = "未测"
POINT_NO_FINDING = "无发现"
POINT_BLANK = "未填"
VALID_POINT_STATUSES = (POINT_UNMEASURED, POINT_NO_FINDING, POINT_BLANK)


def normalize_points(points: Any) -> list[dict[str, str]]:
    """把外部传入的测绘点情况规整为内部结构，非法值留给校验方法报错。"""
    if not isinstance(points, list):
        return []
    normalized: list[dict[str, str]] = []
    for item in points:
        if not isinstance(item, dict):
            normalized.append({"point_id": "", "point_status": "", "reason": "", "remark": ""})
            continue
        normalized.append(
            {
                "point_id": str(item.get("point_id") or "").strip(),
                "point_status": str(item.get("point_status") or "").strip(),
                "reason": str(item.get("reason") or "").strip(),
                "remark": str(item.get("remark") or "").strip(),
            }
        )
    return normalized


def validate_points(points: list[dict[str, str]]) -> list[str]:
    """校验测绘点三态写入，返回逐条错误信息（空列表表示通过）。"""
    errors: list[str] = []
    for index, point in enumerate(points, start=1):
        label = point.get("point_id") or f"第{index}点"
        status = point.get("point_status", "")
        if status not in VALID_POINT_STATUSES:
            errors.append(
                f"测绘点「{label}」的点状态必须是"
                f"「{POINT_UNMEASURED}」「{POINT_NO_FINDING}」「{POINT_BLANK}」三者之一"
            )
            continue
        if status == POINT_UNMEASURED and not point.get("reason"):
            errors.append(f"测绘点「{label}」标记为未测时必须填写缺测原因")
    return errors


class DailyJournalService(BaseModuleService):
    MODULE = "daily_journal"
    ENTITY = "日志档案"
    OPERATION_TERM = "提交日志"
    ACTION_HOLD = None
    LIST_FIELDS = ["发掘日期", "所属探方", "工作内容", "重要发现", "环境条件", "记录人", "到场人员", "备注说明"]
    REQUIRED_FIELDS = ["发掘日期", "所属探方", "工作内容"]
    STATUS_ORDER = ["待填写", "已填写", "已审阅", "需补充"]
    ACTION_RULES = {"提交日志": "已填写", "审阅通过": "已审阅", "退回补充": "需补充"}
    NEGATIVE_ACTIONS = []

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        points = normalize_points(values.get("测绘点情况"))
        point_errors = validate_points(points)
        if point_errors:
            return None, point_errors
        entry, missing = super()._create_entry(values)
        if entry is None:
            return None, missing
        entry["测绘点情况"] = points
        entry["version"] = 1
        entry["history"] = []
        return entry, []

    def revise_entry(
        self, entry_id: int, values: dict[str, Any], *, actor: str
    ) -> tuple[dict[str, Any] | None, str]:
        """修订已登记日志：上一版整体留痕，缺测原因等历史信息不被抹掉。

        三态校验只约束外部写入的测绘点；修订时若未携带新的点位清单，
        保留系统当前点位（含已由补测流程回写的「已测」态），不做重写。
        """
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            points = normalize_points(values.get("测绘点情况"))
            has_point_payload = isinstance(values.get("测绘点情况"), list)
            if has_point_payload:
                point_errors = validate_points(points)
                if point_errors:
                    return None, "；".join(point_errors)
            else:
                points = copy.deepcopy(entry.get("测绘点情况", []))
            snapshot = copy.deepcopy(
                {field: entry.get(field) for field in self.LIST_FIELDS}
            )
            snapshot["测绘点情况"] = copy.deepcopy(entry.get("测绘点情况", []))
            snapshot["version"] = entry.get("version", 1)
            entry.setdefault("history", []).append(
                {"revision_by": actor, "revision": snapshot["version"], "snapshot": snapshot}
            )
            for field in self.LIST_FIELDS:
                if field in values:
                    entry[field] = values.get(field)
            entry["测绘点情况"] = points
            entry["version"] = snapshot["version"] + 1
            return entry, f"日志已修订至第{entry['version']}版，上一版已留痕"

    def unmeasured_points(self) -> list[dict[str, Any]]:
        """列出所有日志中状态为「未测」的点，供补测单生成与看板使用。

        已有测绘记录（如校准人员补交的独立测量记录）的点会带
        ``existing_survey`` 标记：仍在缺测清单里可查，但补测单生成会被拦截，
        不再消耗作业量重复派工。
        """
        result: list[dict[str, Any]] = []
        for journal in store.rows(self.MODULE):
            for point in journal.get("测绘点情况", []):
                if point.get("point_status") != POINT_UNMEASURED:
                    continue
                trench = journal.get("所属探方", "")
                point_id = point.get("point_id", "")
                covered = any(
                    row.get("所属探方") == trench and row.get("测绘对象") == point_id
                    for row in store.rows("survey_mapping")
                )
                result.append(
                    {
                        "journal_id": journal["id"],
                        "trench": trench,
                        "point_id": point_id,
                        "reason": point.get("reason", ""),
                        "remark": point.get("remark", ""),
                        "journal_version": journal.get("version", 1),
                        "existing_survey": covered,
                    }
                )
        return result

    def find_point(self, trench: str, point_id: str) -> dict[str, Any] | None:
        """按探方+点号回溯日志中的测绘点登记（含缺测原因）。"""
        for journal in store.rows(self.MODULE):
            if journal.get("所属探方") != trench:
                continue
            for point in journal.get("测绘点情况", []):
                if point.get("point_id") == point_id:
                    return {
                        "journal_id": journal["id"],
                        "trench": trench,
                        "point_id": point_id,
                        "point_status": point.get("point_status", ""),
                        "reason": point.get("reason", ""),
                        "remark": point.get("remark", ""),
                        "journal_version": journal.get("version", 1),
                    }
        return None
