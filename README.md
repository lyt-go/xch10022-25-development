# 考古发掘资料管理系统

考古学家、发掘技师和文物修复师共同管理考古发掘探方，记录出土遗物遗存，鉴定修复后按发掘规程编制报告归档。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 遗址登记 | `site_register` | 遗址档案 | 遗址编号、遗址名称、所属年代 |
| 探方布设 | `trench_layout` | 探方档案 | 探方编号、所属遗址、边长尺寸 |
| 地层记录 | `stratum_record` | 地层档案 | 所属探方、层位编号、土层描述 |
| 遗物登记 | `artifact_register` | 遗物档案 | 遗物编号、出土地点、出土层位 |
| 遗迹记录 | `feature_record` | 遗迹档案 | 遗迹编号、所属探方、遗迹类型 |
| 摄影记录 | `photography_log` | 照片档案 | 拍摄对象、拍摄类型、拍摄角度 |
| 绘图档案 | `drawing_archive` | 绘图记录 | 绘图编号、绘图对象、绘图类型 |
| 土样采集 | `soil_sample_tag` | 土样档案 | 样品编号、取样探方、取样层位 |
| 测年鉴定 | `dating_test` | 测年记录 | 送检样品、测年方法、测年结果 |
| 文物修复 | `restoration_record` | 修复档案 | 修复对象、病害类型、修复方法 |
| 保存环境 | `conservation_env` | 环境记录 | 保存空间、温度读数、湿度读数 |
| 陶器类型学 | `ceramic_typology` | 类型记录 | 器物编号、器型类型、纹饰描述 |
| 发掘日志 | `daily_journal` | 日志档案 | 发掘日期、所属探方、工作内容、测绘点情况 |
| 测绘记录 | `survey_mapping` | 测绘数据 | 测绘对象、测绘方法、控制点数量、关联补测单 |
| 补测单 | `resurvey_order` | 补测单 | 所属探方、测绘点号、缺测原因、责任班组、开测班组、作业状态 |
| 田野报告 | `field_report` | 报告档案 | 报告编号、所属遗址、报告章节 |
| 学术论文 | `academic_paper` | 论文档案 | 论文标题、研究遗址、作者团队 |
| 合作团队 | `cooperation_team` | 团队档案 | 团队名称、所属机构、参与人员 |
| 公众传播 | `public_outreach` | 传播资料 | 资料名称、传播主题、目标受众 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 补测业务（发掘日志 → 补测单 → 测绘记录）

发掘日志只记工作内容，测绘点以结构化的「测绘点情况」登记，三种写入值严格区分、不能写成同一个值：

| 点状态 | 含义 | 能否生成补测单 |
| --- | --- | --- |
| 未测 | 计划测绘但未完成，必须带缺测原因 | 可以，按原因生成补测单 |
| 无发现 | 探方无发现，不是缺测（如 N10） | 不产生补测任务 |
| 未填 | 日志尚未核实，信息不足 | 不允许自动追加测绘结果或派工 |

补测单（`resurvey_order`）走 `/api/resurvey/*` 专用接口，禁用通用手工登记与通用动作，生命周期为：

`待派工 → 已领单 → 待开测 → 已核销`（未开测可`已作废`）。

关键规则：

- 生成时冻结当时的缺测原因与日志版本；同一点存在未核销补测单、或已有测绘记录（含校准人员补交的独立测量记录）时，拒绝再次生成消耗作业量的派工。
- 领单只记录派工责任、不开测；迟到交接登记为带编号的交接凭据，不改变开测资格。
- 开工申请按领单资格或交接凭据裁定，一个点只能有一个班取得开测资格，冲突申请拒绝并留痕，另一班仍可查交接凭据。
- 提交成果必须关联本补测单、按作业权限核验并回写实际读数；无法核实探方/点号时拒绝，不允许系统自动追加测绘结果。
- 日志修订保留上一版整体快照（`history`），事后可追查最初缺测原因与真正完成的测绘记录。
- 补测单、测绘记录、日志点位的跨模块写入在同一个可重入事务（`store.edit` 支持嵌套）内提交。

端到端验证：`python3 tests/e2e_resurvey.py --base http://127.0.0.1:8000`，
加 `--flip` 切换为接班班组凭迟到交接先取得开测资格的冲突顺序。
