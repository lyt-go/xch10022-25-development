"""补测单领域服务：从未测原因生成并核销补测单。

补测单的业务规则（与发掘日志、测绘记录联动）：

1. 只有日志中状态为「未测」且带缺测原因的点能生成补测单；
   「无发现」不产生补测任务，「未填」信息不足不允许自动追加测绘结果。
2. 同一个点最多存在一张未核销（已核销/已作废之外）的补测单，
   已补测完成的点不能再生成消耗作业量的派工。
3. 原班领单只记录派工责任，不开测；迟到交接登记为可追查的交接凭据，
   不改变开测资格。
4. 一个点只能有一个班取得开测资格：开工申请按交接凭据裁定，
   已被占用时冲突申请被拒绝，责任与凭据全程留痕。
5. 提交成果必须关联本补测单、按作业权限核验并回写实际读数；
   无法核实探方/点号时拒绝，不允许系统自动追加测绘结果。
6. 补测单生成时冻结当时的缺测原因与日志版本，事后日志修订也可追溯。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.services.base import BaseModuleService
from app.services.daily_journal import (
    POINT_BLANK,
    POINT_NO_FINDING,
    POINT_UNMEASURED,
)
from app.store import store

# 补测单状态机
ST_DRAFT = "待派工"
ST_CLAIMED = "已领单"
ST_READY = "待开测"
ST_MEASURED = "已施测"
ST_CLOSED = "已核销"
ST_VOID = "已作废"
ACTIVE_STATUSES = (ST_DRAFT, ST_CLAIMED, ST_READY, ST_MEASURED)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ResurveyOrderService(BaseModuleService):
    MODULE = "resurvey_order"
    ENTITY = "补测单"
    OPERATION_TERM = "生成补测单"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "补测单编号", "所属探方", "测绘点号", "缺测原因", "来源日志",
        "日志版本", "责任班组", "开测班组", "作业状态", "测绘记录",
        "实际读数", "生成时间", "核销时间", "备注说明",
    ]
    REQUIRED_FIELDS = ["所属探方", "测绘点号"]
    STATUS_ORDER = [ST_DRAFT, ST_CLAIMED, ST_READY, ST_MEASURED, ST_CLOSED, ST_VOID]
    ACTION_RULES: dict[str, str] = {}
    NEGATIVE_ACTIONS = []

    # ---- 列表/看板 -----------------------------------------------------

    def list_orders(
        self,
        *,
        trench: str | None = None,
        status: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = list(store.rows(self.MODULE))
        if trench:
            rows = [row for row in rows if trench in str(row.get("所属探方", ""))]
        if status:
            rows = [row for row in rows if row.get("作业状态") == status]
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    def get_order(self, order_id: int) -> dict[str, Any] | None:
        return store.find(self.MODULE, order_id)

    # ---- 禁用通用资源入口，补测单只能走领域动作 --------------------------

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        """补测单必须由未测原因经专用流程生成，禁止通用手工登记绕过校验。"""
        return None, ["补测单只能依据发掘日志的未测原因，通过「生成补测单」流程创建，不支持手工登记"]

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        return None, "补测单不支持通用动作，请使用领单/交接/开工/提交成果等补测专用接口"

    # ---- 生成 ----------------------------------------------------------

    def generate_order(
        self, trench: str, point_id: str, *, actor: str, remark: str = ""
    ) -> tuple[dict[str, Any] | None, str]:
        """从未测原因生成补测单；无发现/未填/已完成/重复派工一律拒绝。"""
        with store.edit(self.MODULE):
            journal_svc = self._journal_service()
            with store.edit("daily_journal"):
                point = journal_svc.find_point(trench, point_id)
            if point is None:
                return None, f"无法在发掘日志中核实探方「{trench}」的点「{point_id}」，不允许自动生成补测单"
            status = point["point_status"]
            if status == POINT_NO_FINDING:
                return None, "该点登记为「无发现」，属于探方无发现，不产生补测任务"
            if status == POINT_BLANK:
                return None, "该点状态为「未填」，日志尚未核实，不允许自动追加测绘结果或派工"
            if status != POINT_UNMEASURED:
                return None, f"该点状态为「{status}」，不属于未测，不能生成补测单"
            if not point.get("reason"):
                return None, "未测点缺少缺测原因，无法生成可追溯的补测单"
            # 已存在未核销补测单 → 拒绝重复派工（避免重复消耗作业量）
            for order in store.rows(self.MODULE):
                if (
                    order.get("所属探方") == trench
                    and order.get("测绘点号") == point_id
                    and order.get("作业状态") in ACTIVE_STATUSES
                ):
                    return None, f"该点已有未核销补测单 {order.get('补测单编号')}，不能重复生成派工"
            # 该点已有正式测绘记录（如校准人员独立补交）→ 不再派工
            if self._existing_survey(trench, point_id):
                return None, "该点已有测绘记录，无需再生成消耗作业量的补测派工"

            rows = store.rows(self.MODULE)
            order_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
            order = {
                "id": order_id,
                "补测单编号": f"BC-{order_id:04d}",
                "所属探方": trench,
                "测绘点号": point_id,
                "缺测原因": point["reason"],          # 冻结生成时的缺测原因
                "来源日志": f"daily_journal#{point['journal_id']}",
                "日志版本": point["journal_version"],  # 冻结当时日志版本
                "责任班组": "",
                "开测班组": "",
                "作业状态": ST_DRAFT,
                "测绘记录": "",
                "实际读数": "",
                "生成时间": _now(),
                "核销时间": "",
                "备注说明": remark,
                "status": ST_DRAFT,
                "pending": True,
                "abnormal": False,
                "claim_history": [],
                "handover_credentials": [],
                "start_requests": [],
                "audit_trail": [
                    {"time": _now(), "actor": actor, "action": "生成补测单",
                     "detail": f"依据日志第{point['journal_version']}版缺测原因「{point['reason']}」生成"}
                ],
            }
            rows.append(order)
            return order, f"补测单 {order['补测单编号']} 已生成，待班组领单"

    # ---- 领单（派工责任，不开测） --------------------------------------

    def claim_order(self, order_id: int, *, crew: str, actor: str) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            order = self._require_order(order_id)
            if order is None:
                return None, f"补测单 {order_id} 不存在"
            if order["作业状态"] in (ST_CLOSED, ST_VOID):
                return None, f"补测单已{order['作业状态']}，不能再领单"
            if order["作业状态"] != ST_DRAFT:
                return None, f"补测单当前为「{order['作业状态']}」，已被 {order.get('责任班组')} 领走"
            order["责任班组"] = crew
            order["作业状态"] = ST_CLAIMED
            order["status"] = ST_CLAIMED
            order["claim_history"].append({"crew": crew, "actor": actor, "time": _now()})
            order["audit_trail"].append(
                {"time": _now(), "actor": actor, "action": "领单",
                 "detail": f"{crew} 领取派工，取得作业资格但尚未开测"})
            return order, f"{crew} 已领取 {order['补测单编号']}，处于已领单未开测"

    # ---- 迟到交接（凭据，不改资格） ------------------------------------

    def register_handover(
        self, order_id: int, *, from_crew: str, to_crew: str, actor: str, note: str = ""
    ) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            order = self._require_order(order_id)
            if order is None:
                return None, f"补测单 {order_id} 不存在"
            if order["作业状态"] in (ST_CLOSED, ST_VOID):
                return None, f"补测单已{order['作业状态']}，交接不再受理"
            credential = {
                "credential_id": f"HJ-{len(order['handover_credentials']) + 1:03d}",
                "from_crew": from_crew,
                "to_crew": to_crew,
                "actor": actor,
                "note": note,
                "time": _now(),
            }
            order["handover_credentials"].append(credential)
            order["audit_trail"].append(
                {"time": _now(), "actor": actor, "action": "迟到交接",
                 "detail": f"{from_crew} → {to_crew} 的交接凭据 {credential['credential_id']}（不改变开测资格）"})
            return order, f"交接凭据 {credential['credential_id']} 已登记，两班均可凭资格申请开测"

    # ---- 开工申请（独占裁定，冲突拒绝） --------------------------------

    def request_start(self, order_id: int, *, crew: str, actor: str) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            order = self._require_order(order_id)
            if order is None:
                return None, f"补测单 {order_id} 不存在"
            if order["作业状态"] in (ST_CLOSED, ST_VOID):
                return None, f"补测单已{order['作业状态']}，不能申请开测"
            request = {"crew": crew, "actor": actor, "time": _now(), "granted": False, "reason": ""}

            if order.get("开测班组"):
                request["reason"] = f"开测资格已由 {order['开测班组']} 取得，同一点位禁止重复开测"
                order["start_requests"].append(request)
                order["audit_trail"].append(
                    {"time": _now(), "actor": actor, "action": "开工申请冲突",
                     "detail": f"{crew} 申请被拒：{request['reason']}"})
                return None, request["reason"]

            # 资格校验：领单班组，或持有指向本班交接凭据的接班班组
            handover_targets = {
                c.get("to_crew") for c in order.get("handover_credentials", [])
            }
            if crew != order.get("责任班组") and crew not in handover_targets:
                request["reason"] = f"{crew} 既未领单也无交接凭据，不具备该点作业权限"
                order["start_requests"].append(request)
                order["audit_trail"].append(
                    {"time": _now(), "actor": actor, "action": "开工申请越权",
                     "detail": request["reason"]})
                return None, request["reason"]

            # 独占授予开测资格
            request["granted"] = True
            via = "领单资格" if crew == order.get("责任班组") else "迟到交接凭据"
            order["start_requests"].append(request)
            order["开测班组"] = crew
            order["作业状态"] = ST_READY
            order["status"] = ST_READY
            detail = f"{crew} 凭{via}取得唯一开测资格"
            if crew != order.get("责任班组") and order.get("责任班组"):
                # 接班班组取得资格意味着原领单班组的作业责任已交出，
                # 责任转移必须在审计链中可追查，交接凭据另存可查。
                detail += f"；原领单班组 {order['责任班组']} 的作业责任已交出，交接凭据可查"
            order["audit_trail"].append(
                {"time": _now(), "actor": actor, "action": "批准开测", "detail": detail})
            return order, f"{crew} 已取得 {order['补测单编号']} 的开测资格"

    # ---- 提交成果（关联补测单 + 权限核验 + 回写读数） -------------------

    def submit_result(
        self,
        order_id: int,
        *,
        crew: str,
        actor: str,
        readings: str,
        survey_values: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, str]:
        # 补测单、测绘记录、日志点位要在同一个事务里提交，
        # 先把两个联动模块登记进当前事务，后续嵌套 edit 不会另开连接。
        with store.edit(self.MODULE), store.edit("survey_mapping"), store.edit("daily_journal"):
            order = self._require_order(order_id)
            if order is None:
                return None, f"补测单 {order_id} 不存在"
            if order["作业状态"] not in (ST_READY, ST_MEASURED):
                return None, f"补测单当前为「{order['作业状态']}」，尚未取得开测资格，不能提交成果"
            if crew != order.get("开测班组"):
                return None, (
                    f"作业权限核验失败：开测资格属于 {order.get('开测班组')}，"
                    f"{crew} 无权提交该点成果"
                )
            if not str(readings or "").strip():
                return None, "缺少实际读数，无法回写测绘成果"

            # 在同一事务内落测绘记录：必须带本补测单编号，无法核实点位则拒绝
            survey_svc = self._survey_service()
            trench = order["所属探方"]
            point_id = order["测绘点号"]
            point = self._journal_service().find_point(trench, point_id)
            if point is None:
                return None, "无法核实探方与测绘点，不允许自动追加测绘结果"
            if self._existing_survey(trench, point_id):
                return None, "该点已存在测绘记录，禁止重复计入成果"

            values = dict(survey_values)
            values.setdefault("测绘对象", point_id)
            values.setdefault("测绘方法", "补测")
            values.setdefault("控制点数量", 1)
            values["所属探方"] = trench
            values["关联补测单"] = order["补测单编号"]
            values["实际读数"] = readings
            values["记录来源"] = "补测成果"
            entry, missing = survey_svc.create_entry(values)
            if entry is None:
                return None, f"测绘记录登记失败，缺少字段：{'、'.join(missing)}"

            # 回写补测单并核销
            order["测绘记录"] = f"survey_mapping#{entry['id']}"
            order["实际读数"] = readings
            order["作业状态"] = ST_CLOSED
            order["status"] = ST_CLOSED
            order["pending"] = False
            order["核销时间"] = _now()
            order["audit_trail"].append(
                {"time": _now(), "actor": actor, "action": "提交成果并核销",
                 "detail": f"{crew} 关联 {order['补测单编号']} 回写读数，测绘记录 #{entry['id']}"})

            # 回写日志点位：未测 → 已测（带补测关联），历史版本仍保留原缺测原因
            self._mark_journal_point_done(trench, point_id, order["补测单编号"])
            return order, f"补测单 {order['补测单编号']} 已核销，实际读数已回写至测绘记录 #{entry['id']}"

    # ---- 作废（未开测时允许，留痕） ------------------------------------

    def void_order(self, order_id: int, *, actor: str, reason: str) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            order = self._require_order(order_id)
            if order is None:
                return None, f"补测单 {order_id} 不存在"
            if order["作业状态"] in (ST_CLOSED, ST_VOID):
                return None, f"补测单已{order['作业状态']}，不能作废"
            if order.get("开测班组"):
                return None, "已有班组取得开测资格，不能直接作废"
            order["作业状态"] = ST_VOID
            order["status"] = ST_VOID
            order["pending"] = False
            order["audit_trail"].append(
                {"time": _now(), "actor": actor, "action": "作废", "detail": reason})
            return order, f"补测单 {order['补测单编号']} 已作废"

    # ---- 内部工具 ------------------------------------------------------

    def _require_order(self, order_id: int) -> dict[str, Any] | None:
        return store.find(self.MODULE, order_id)

    def _journal_service(self):
        from app.services import service_for
        return service_for("daily_journal")

    def _survey_service(self):
        from app.services import service_for
        return service_for("survey_mapping")

    def _existing_survey(self, trench: str, point_id: str) -> dict[str, Any] | None:
        for row in store.rows("survey_mapping"):
            if row.get("所属探方") == trench and row.get("测绘对象") == point_id:
                return row
        return None

    def _mark_journal_point_done(self, trench: str, point_id: str, order_no: str) -> None:
        for journal in store.rows("daily_journal"):
            if journal.get("所属探方") != trench:
                continue
            for point in journal.get("测绘点情况", []):
                if point.get("point_id") == point_id and point.get("point_status") == POINT_UNMEASURED:
                    point["point_status"] = "已测"
                    point["reason"] = ""
                    point["remark"] = f"经补测单 {order_no} 完成补测"

    def domain_snapshot(self) -> dict[str, Any]:
        rows = store.rows(self.MODULE)
        by_status = {
            status: sum(1 for row in rows if row.get("作业状态") == status)
            for status in self.STATUS_ORDER
        }
        return {
            "module": self.MODULE,
            "entity": self.ENTITY,
            "artifact": "补测单状态记录",
            "count": len(rows),
            "by_status": by_status,
            "abnormal": sum(1 for row in rows if row.get("abnormal")),
        }
