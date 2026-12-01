#!/usr/bin/env python3
"""补测单业务端到端验证。

通过真实 HTTP 接口跑完整业务剧本，校验以下规则：
- 日志测绘点三态（未测/无发现/未填）写入互相独立、非法值被拒；
- 只有未测点能生成补测单；N10（无发现）不产生补测任务；
- 原班领单不开测，迟到交接只生成凭据、两班都仍可申请开测；
- 同一点只能有一个班取得开测资格，冲突申请被拒，另一班可查交接凭据；
- 提交成果必须关联补测单、按作业权限核验并回写实际读数；
- 已补测/已有独立记录的点不能再生成消耗作业量的派工；
- 日志修订留痕，事后可追查上一版缺测原因。

用法：python e2e_resurvey.py --base http://127.0.0.1:8000 [--flip]
--flip：调换开测申请顺序，由新班（凭交接凭据）先取得资格。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


def api(path: str) -> str:
    """对查询串中的中文做百分号编码，路径部分保持原样；已编码内容保持幂等。"""
    if "?" not in path:
        return path
    head, query = path.split("?", 1)
    return f"{head}?{urllib.parse.quote(query, safe='=&%')}"

PASS = 0
FAIL = 0


def call(method: str, path: str, payload: dict | None = None, retries: int = 20):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    last_error: Exception | None = None
    for attempt in range(retries):
        req = urllib.request.Request(
            api(path), data=data, method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            try:
                return exc.code, json.loads(raw)
            except json.JSONDecodeError:
                last_error = RuntimeError(f"非 JSON 响应({exc.code})：{raw[:120]}")
        except (urllib.error.URLError, json.JSONDecodeError) as exc:
            last_error = exc
        # 服务启动窗口内建表可能尚未完成，退避后重试。
        time.sleep(0.5)
    raise RuntimeError(f"请求 {method} {path} 重试{retries}次仍失败：{last_error}")


def check(name: str, condition: bool, detail: str = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  ✅ {name}")
    else:
        FAIL += 1
        print(f"  ❌ {name} {detail}")


def ok(name: str, status: int, body: dict, expected_msg: str = "") -> dict:
    good = status == 200 and body.get("ok") is True
    if expected_msg:
        good = good and expected_msg in body.get("message", "")
    check(name, good, f"HTTP {status} body={body}")
    return body.get("entry") or {}


def rejected(name: str, status: int, body: dict, expected_msg: str) -> None:
    good = status == 200 and body.get("ok") is False and expected_msg in body.get("message", "")
    check(name, good, f"HTTP {status} body={body}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8000")
    parser.add_argument("--flip", action="store_true", help="新班先申请开测的冲突顺序")
    args = parser.parse_args()
    base = args.base.rstrip("/")

    print("== 0. 健康检查与种子数据 ==")
    status, body = call("GET", f"{base}/api/health")
    check("服务健康", status == 200 and body["ok"] is True, str(body))

    status, body = call("GET", f"{base}/api/resurvey/unmeasured-points")
    points = body["items"]
    n9 = [p for p in points if p["trench"] == "N9"]
    check("N9 两个未测点都在待办看板", {p["point_id"] for p in n9} == {"N9-北1", "N9-北2"}, str(n9))
    bei2 = next(p for p in n9 if p["point_id"] == "N9-北2")
    check("北2标记已有独立测绘记录（校准人员补交）", bei2["existing_survey"] is True, str(bei2))
    bei1 = next(p for p in n9 if p["point_id"] == "N9-北1")
    check("北1无既有测绘记录、缺测原因是停电",
          bei1["existing_survey"] is False and bei1["reason"] == "停电", str(bei1))
    check("N10 不出现在未测看板（无发现不产生任务）",
          all(p["trench"] != "N10" for p in points), str(points))

    # 校准人员另交的北2独立测量记录：可在测绘记录中查到，不挂任何补测单
    status, body = call("GET", f"{base}/api/survey_mapping?{urllib.parse.urlencode({'测绘对象': 'N9-北2'})}")
    independent = body["items"]
    check("北2独立测量记录可查", len(independent) == 1, str(independent))
    if independent:
        row = independent[0]
        check("独立点不关联补测单、来源为独立测量记录",
              row.get("关联补测单") == "" and row.get("记录来源") == "独立测量记录"
              and row.get("实际读数"), str(row))

    print("== 1. 三态写入校验（未测/无发现/未填不得混写） ==")
    # 1a. 未测缺原因 → 拒绝
    status, body = call("POST", f"{base}/api/daily_journal", {
        "values": {
            "发掘日期": "2026-11-30", "所属探方": "T-校验", "工作内容": "校验用",
            "测绘点情况": [{"point_id": "P1", "point_status": "未测"}],
        }})
    rejected("未测必须带缺测原因", status, body, "必须填写缺测原因")
    # 1b. 非法点状态 → 拒绝
    status, body = call("POST", f"{base}/api/daily_journal", {
        "values": {
            "发掘日期": "2026-11-30", "所属探方": "T-校验", "工作内容": "校验用",
            "测绘点情况": [{"point_id": "P2", "point_status": "已完成"}],
        }})
    rejected("点状态只能是三态之一", status, body, "三者之一")
    # 1c. 三种合法值可区分落库
    status, body = call("POST", f"{base}/api/daily_journal", {
        "values": {
            "发掘日期": "2026-11-30", "所属探方": "T-校验", "工作内容": "三态校验",
            "测绘点情况": [
                {"point_id": "A", "point_status": "未测", "reason": "设备故障"},
                {"point_id": "B", "point_status": "无发现"},
                {"point_id": "C", "point_status": "未填"},
            ],
        }})
    journal = ok("三态分别落库成功", status, body)
    stored = {p["point_id"]: p["point_status"] for p in journal["测绘点情况"]}
    check("未测/无发现/未填保持三个不同的值",
          stored == {"A": "未测", "B": "无发现", "C": "未填"}, str(stored))

    print("== 2. 补测单生成的准入拦截 ==")
    # 无发现（N10）
    status, body = call("POST", f"{base}/api/resurvey/orders/generate",
                        {"trench": "N10", "point_id": "N10-全区", "actor": "调度员"})
    rejected("N10 无发现不产生补测任务", status, body, "不产生补测任务")
    # 未填
    status, body = call("POST", f"{base}/api/resurvey/orders/generate",
                        {"trench": "T-校验", "point_id": "C", "actor": "调度员"})
    rejected("未填不允许自动追加/派工", status, body, "未填")
    # 无法核实的探方点
    status, body = call("POST", f"{base}/api/resurvey/orders/generate",
                        {"trench": "N9", "point_id": "不存在点", "actor": "调度员"})
    rejected("无法核实点位时拒绝生成", status, body, "无法在发掘日志中核实")
    # 北2 已有独立测量记录
    status, body = call("POST", f"{base}/api/resurvey/orders/generate",
                        {"trench": "N9", "point_id": "N9-北2", "actor": "调度员"})
    rejected("北2已有测绘记录，不再消耗作业量派工", status, body, "已有测绘记录")
    # 北1 正常生成
    status, body = call("POST", f"{base}/api/resurvey/orders/generate",
                        {"trench": "N9", "point_id": "N9-北1", "actor": "调度员"})
    order = ok("北1补测单生成", status, body)
    oid = order["id"]
    order_no = order["补测单编号"]
    check("生成时冻结缺测原因「停电」与日志版本",
          order["缺测原因"] == "停电" and order["日志版本"] == 1, str(order))
    # 重复生成 → 拒绝
    status, body = call("POST", f"{base}/api/resurvey/orders/generate",
                        {"trench": "N9", "point_id": "N9-北1", "actor": "调度员"})
    rejected("同点未核销补测单禁止重复派工", status, body, "不能重复生成派工")

    print("== 2b. 核销前修订日志，冻结当时缺测原因（审阅追溯链） ==")
    status, body = call("POST", f"{base}/api/resurvey/journals/4/revision", {
        "actor": "审阅人",
        "values": {"工作内容": "N9 探方控制点测绘；停电缺测两点，补测处置已立项"}})
    pre_close_journal = ok("核销前日志可修订且版本递增", status, body)
    check("修订后版本为2", pre_close_journal["version"] == 2, str(pre_close_journal.get("version")))
    v1_snapshot = pre_close_journal["history"][0]["snapshot"]
    v1_points = {p["point_id"]: p for p in v1_snapshot["测绘点情况"]}
    check("第1版快照保留北1未测+停电原因",
          v1_points["N9-北1"]["point_status"] == "未测"
          and v1_points["N9-北1"]["reason"] == "停电", str(v1_points))
    # 补测单冻结的仍是生成时（第1版）的日志版本与原因，不受修订影响
    status, body = call("GET", f"{base}/api/resurvey/orders/{oid}")
    check("补测单仍锚定第1版日志与停电原因",
          body["日志版本"] == 1 and body["缺测原因"] == "停电", str(body))

    print("== 3. 原班领单但不执行 ==")
    status, body = call("POST", f"{base}/api/resurvey/orders/{oid}/claim",
                        {"crew": "甲班", "actor": "甲班班长"})
    order = ok("甲班（原班）领单", status, body, "已领单未开测")
    check("领单后责任班组=甲班、开测班组仍为空",
          order["责任班组"] == "甲班" and order["开测班组"] == "", str(order))
    status, body = call("POST", f"{base}/api/resurvey/orders/{oid}/claim",
                        {"crew": "乙班", "actor": "乙班班长"})
    rejected("已领单的补测单不能被另一班再领", status, body, "已被")

    print("== 4. 迟到的旧交接（凭据，不改资格） ==")
    status, body = call("POST", f"{base}/api/resurvey/orders/{oid}/handover", {
        "from_crew": "甲班", "to_crew": "乙班", "actor": "交接员",
        "note": "停电当日的旧交接，迟到送达"})
    order = ok("交接凭据登记", status, body)
    cred = order["handover_credentials"][-1]
    check("交接凭据指向 甲班→乙班 且可查编号",
          cred["from_crew"] == "甲班" and cred["to_crew"] == "乙班" and cred["credential_id"],
          str(cred))
    check("交接登记后两班都仍未取得开测资格", order["开测班组"] == "", str(order))
    # 无关班组越权申请
    status, body = call("POST", f"{base}/api/resurvey/orders/{oid}/start",
                        {"crew": "丙班", "actor": "丙班组员"})
    rejected("无资格班组开工申请被拒", status, body, "不具备该点作业权限")

    print("== 5. 可能冲突的开工申请（独占裁定） ==")
    if args.flip:
        first, second = "乙班", "甲班"
        first_basis, second_basis = "交接凭据", "领单"
    else:
        first, second = "甲班", "乙班"
        first_basis, second_basis = "领单", "交接凭据"
    status, body = call("POST", f"{base}/api/resurvey/orders/{oid}/start",
                        {"crew": first, "actor": f"{first}组员"})
    order = ok(f"{first}凭{first_basis}资格先取得开测", status, body, "开测资格")
    check("开测班组唯一且为先申请班", order["开测班组"] == first, str(order))
    status, body = call("POST", f"{base}/api/resurvey/orders/{oid}/start",
                        {"crew": second, "actor": f"{second}组员"})
    rejected(f"{second}冲突开工申请被拒（北点只能一班开测）", status, body, "禁止重复开测")
    # 复查单据：另一班可查到交接凭据，申请冲突留痕
    status, body = call("GET", f"{base}/api/resurvey/orders/{oid}")
    order = body
    check("另一班仍可查到交接凭据",
          any(c["to_crew"] == "乙班" for c in order["handover_credentials"]), str(order))
    check("冲突申请已留痕（granted=false）",
          any(r["crew"] == second and r["granted"] is False for r in order["start_requests"]),
          str(order["start_requests"]))
    if args.flip:
        check("甲班交出责任的审计说明可追溯",
              any("作业责任已交出" in t["detail"] for t in order["audit_trail"]),
              str(order["audit_trail"]))

    print("== 6. 按作业权限提交成果并核销 ==")
    readings = "X=4820.117 Y=3711.402 H=42.853"
    # 未取得资格的班提交 → 拒绝
    status, body = call("POST", f"{base}/api/resurvey/orders/{oid}/submit", {
        "crew": second, "actor": f"{second}组员", "readings": readings, "survey_values": {}})
    rejected("非开测班组提交成果被权限核验拦截", status, body, "无权提交")
    # 空读数 → 拒绝
    status, body = call("POST", f"{base}/api/resurvey/orders/{oid}/submit", {
        "crew": first, "actor": f"{first}组员", "readings": "   ", "survey_values": {}})
    rejected("缺少实际读数不允许核销", status, body, "缺少实际读数")
    # 正式提交
    status, body = call("POST", f"{base}/api/resurvey/orders/{oid}/submit", {
        "crew": first, "actor": f"{first}测绘员", "readings": readings,
        "survey_values": {"测图比例": "1:100", "测绘人": f"{first}测绘员",
                          "测绘日期": "2026-12-01", "测绘成果": "N9北1补测坐标"}})
    order = ok("补测成果提交并核销", status, body, "已核销")
    check("补测单回写实际读数", order["实际读数"] == readings, str(order))
    survey_ref = order["测绘记录"]
    check("补测单关联测绘记录", survey_ref.startswith("survey_mapping#"), str(order))

    print("== 7. 测绘记录与日志回写 ==")
    survey_id = int(survey_ref.split("#")[1])
    status, body = call("GET", f"{base}/api/survey_mapping/{survey_id}")
    survey = body
    check("测绘记录关联本次补测单编号", survey.get("关联补测单") == order_no, str(survey))
    check("测绘记录回写实际读数", survey.get("实际读数") == readings, str(survey))
    check("测绘对象与探方可核实", survey.get("测绘对象") == "N9-北1" and survey.get("所属探方") == "N9",
          str(survey))
    # 通用动作「提交成果」在关联单据已核销时放行；读数缺失场景由种子外另造验证
    status, body = call("POST", f"{base}/api/survey_mapping/{survey_id}/actions",
                        {"action": "提交成果"})
    check("带补测关联的测绘记录可提交成果（已出图）",
          status == 200 and body.get("ok") and body["entry"]["status"] == "已出图", str(body))
    # 日志点位已从「未测」改为「已测」
    status, body = call("GET", f"{base}/api/daily_journal/4")
    journal4 = body
    p1 = next(p for p in journal4["测绘点情况"] if p["point_id"] == "N9-北1")
    check("日志北1已回写为已测", p1["point_status"] == "已测", str(p1))
    p2 = next(p for p in journal4["测绘点情况"] if p["point_id"] == "N9-北2")
    check("北2仍保持未测登记（由独立记录覆盖，未被自动改动）", p2["point_status"] == "未测", str(p2))

    print("== 8. 已补测点不能再生成派工；审计可追溯 ==")
    status, body = call("POST", f"{base}/api/resurvey/orders/generate",
                        {"trench": "N9", "point_id": "N9-北1", "actor": "调度员"})
    rejected("已补测点再次生成被拦截（派工/已测两条防线任一命中）",
             status, body, "不能")
    status, body = call("GET", f"{base}/api/resurvey/orders/{oid}")
    order = body
    actions = [t["action"] for t in order["audit_trail"]]
    for required in ("生成补测单", "领单", "迟到交接", "批准开测", "提交成果并核销"):
        check(f"审计链包含「{required}」", required in actions, str(actions))
    check("冻结的缺测原因仍为停电", order["缺测原因"] == "停电", str(order))

    print("== 9. 核销后日志再修订：多版本留痕，最初缺测原因仍可追查 ==")
    # 修订只改工作内容、不携带点位清单：系统回写的点位状态必须原样保留
    status, body = call("POST", f"{base}/api/resurvey/journals/4/revision", {
        "actor": "审阅人",
        "values": {
            "工作内容": "N9 探方控制点测绘；北1经补测完成，北2由校准人员独立补测",
        }})
    revised = ok("核销后日志修订成功并版本递增", status, body)
    check("版本号升到3", revised["version"] == 3, str(revised.get("version")))
    check("未携带点位清单时系统点位状态保留",
          {p["point_id"]: p["point_status"] for p in revised["测绘点情况"]}
          == {"N9-北1": "已测", "N9-北2": "未测", "N9-中1": "已测"},
          str(revised["测绘点情况"]))
    history = revised["history"]
    check("两个历史版本快照都在", len(history) == 2, str(len(history)))
    # 最初第1版（核销前修订时冻结）仍保留原始缺测原因
    first_snapshot = next(h for h in history if h["snapshot"]["version"] == 1)
    first_points = {p["point_id"]: p for p in first_snapshot["snapshot"]["测绘点情况"]}
    check("最初第1版北1缺测原因「停电」仍可追查",
          first_points["N9-北1"]["point_status"] == "未测"
          and first_points["N9-北1"]["reason"] == "停电", str(first_points))
    # 修订时若显式写入非法三态值，校验同样生效
    status, body = call("POST", f"{base}/api/resurvey/journals/4/revision", {
        "actor": "审阅人",
        "values": {"测绘点情况": [{"point_id": "X", "point_status": "空白"}]}})
    rejected("修订时三态校验同样生效", status, body, "三者之一")
    # 修订接口的失败不能产生新版本（上一次成功修订后仍停留在第3版）
    status, body = call("GET", f"{base}/api/daily_journal/4")
    check("失败的修订不留版本垃圾", body["version"] == 3, str(body.get("version")))

    print("== 10. 补测单列表与 N10 全流程零任务 ==")
    status, body = call("GET", f"{base}/api/resurvey/orders")
    orders = body["items"]
    check("列表只含北1一张补测单且已核销",
          len(orders) == 1 and orders[0]["作业状态"] == "已核销"
          and orders[0]["测绘点号"] == "N9-北1", str(orders))
    status, body = call("GET", f"{base}/api/resurvey/orders?status=已核销")
    check("按状态筛选已核销", body["total"] == 1, str(body))
    check("全程没有任何 N10 补测单",
          all(o["所属探方"] != "N10" for o in orders), str(orders))

    print(f"\n结果：通过 {PASS} 项，失败 {FAIL} 项（flip={args.flip}）")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
