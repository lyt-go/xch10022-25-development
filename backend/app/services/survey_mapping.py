"""测绘记录领域服务。

补测成果通过补测单服务落库，本服务在通用骨架之外补充两条硬校验：

- 「提交成果」必须关联一张补测单（补测场景），测绘记录带「关联补测单」字段；
- 关联的补测单必须真实存在且已核销到本记录，无法核实探方时不允许自动追加测绘结果。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class SurveyMappingService(BaseModuleService):
    MODULE = "survey_mapping"
    ENTITY = "测绘数据"
    OPERATION_TERM = "开始测绘"
    ACTION_HOLD = None
    LIST_FIELDS = ["测绘对象", "测绘方法", "控制点数量", "测图比例", "测绘成果", "测绘人", "测绘日期", "备注说明"]
    REQUIRED_FIELDS = ["测绘对象", "测绘方法", "控制点数量"]
    STATUS_ORDER = ["待测绘", "已测绘", "已出图", "已归档"]
    ACTION_RULES = {"开始测绘": "已测绘", "提交成果": "已出图", "归档图纸": "已归档"}
    NEGATIVE_ACTIONS = []

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super()._create_entry(values)
        if entry is None:
            return None, missing
        # 补测成果与独立测量记录都保留溯源字段；普通记录为空串。
        for extra in ("关联补测单", "实际读数", "所属探方", "记录来源"):
            entry[extra] = values.get(extra, "")
        return entry, []

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action == "提交成果":
            order_no = str(entry.get("关联补测单") or "").strip()
            if order_no:
                order = self._find_resurvey_order(order_no)
                if order is None:
                    return None, f"关联补测单 {order_no} 无法核实，不允许提交成果"
                if order.get("测绘记录") != f"survey_mapping#{entry_id}":
                    return None, "补测单未核销到本测绘记录，作业权限核验未通过"
                if not str(entry.get("实际读数") or "").strip():
                    return None, "缺少实际读数，不能提交补测成果"
        return super()._run_action(entry_id, action)

    @staticmethod
    def _find_resurvey_order(order_no: str) -> dict[str, Any] | None:
        return next(
            (
                row for row in store.rows("resurvey_order")
                if row.get("补测单编号") == order_no
            ),
            None,
        )
