# 水文水资源监测系统

水文工程师、测站值守员和数据分析师共同管理水文测站的流量水位监测，记录水质采样数据和洪水预警，核验报汛数据后编制水资源公报。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/views/ReconcileView.vue       库容核对一致性工作台（100→102 闭环）
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/                          统一请求封装（含 reconcile.ts）
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py          通用查询/导出/登记/动作接口
│   ├── app/routers/reconcile.py          库容核对一致性接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑（含 capacity_reconcile.py）
│   ├── app/reconcile_seed.py             100→102 场景与已签发追溯种子
│   ├── app/services/base.py     共享服务骨架
│   ├── app/store.py          内存数据仓库与示例数据（SQLite + JSON）
│   ├── tests/                 核对一致性 unittest（含并发消费测试）
│   └── scripts/               HTTP 端到端核对脚本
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
| 测站登记 | `station_register` | 测站档案 | 测站编号、测站名称、所在流域 |
| 水位监测 | `water_level` | 水位数据 | 关联测站、水位值、警戒水位 |
| 流量监测 | `flow_rate` | 流量数据 | 关联测站、流量值、流速 |
| 雨量监测 | `rainfall_monitor` | 雨量数据 | 关联测站、时段雨量、日雨量 |
| 水质监测 | `water_quality` | 水质数据 | 采样断面、采样深度、水温 |
| 泥沙测验 | `sediment_test` | 泥沙数据 | 关联测站、含沙量、输沙率 |
| 洪水预警 | `flood_warning` | 预警信息 | 预警编号、影响流域、预警等级 |
| 报汛电报 | `report_telegram` | 报汛档案 | 发报测站、发报时间、水情要素 |
| 仪器校准 | `instrument_calib` | 校准记录 | 仪器名称、仪器编号、校准参数 |
| 地下水监测 | `groundwater_level` | 地下水位 | 监测井号、井位坐标、地下水埋深 |
| 水资源公报 | `water_resource` | 公报档案 | 公报年份、公报范围、水资源量 |
| 水库运行 | `reservoir_oper` | 调度档案 | 水库名称、库水位、库容 |
| 流域调查 | `basin_survey` | 调查报告 | 调查流域、调查内容、地貌特征 |
| 应急演练 | `emergency_drill` | 演练记录 | 演练方案、参与单位、演练科目 |
| 资料整编 | `hydrology_archive` | 整编档案 | 整编年度、整编项目、原始数据 |
| 污染事件 | `pollution_event` | 事件档案 | 事件编号、发生河段、污染物 |
| 经费预算 | `expend_budget` | 预算台账 | 预算项目、预算年度、预算金额 |
| 公众服务 | `public_service` | 服务记录 | 服务内容、服务对象、服务方式 |

## 库容核对一致性（水库运行记录 × 水资源公报采纳）

在 18 个通用模块之外，新增了跨模块的**库容核对一致性工作台**（前端导航「库容核对一致性」，路由 `/reconcile`；
后端 `app/routers/reconcile.py` + `app/services/capacity_reconcile.py` + `app/reconcile_seed.py`，
数据保存在同一 SQLite 的 `reconcile_collections / reconcile_consumption / reconcile_bulletin_receipt` 表）。

它落实以下控制，并用一条可重复演练的 100→102 剧本串起：

- **重开拟稿可区分两类库容**：`GET /api/reconcile/cases/{case_id}` 返回 `capacity_lines`，
  「已采用库容」（拟稿锁定依据/回执已消费）与「仍在校核库容」（更正后续核对、下一时段核对）分行展示，
  每行带校核凭证或核对单、对应的运行确认人/时间，并回链 `reservoir_oper` 运行记录。
  水资源公报、水库运行两个通用工作台的列表也新增「核对一致性」列与跳转。
- **同一时段 100 先填、102 更正后到**：种子案例 `RC-QLAN-20261120`（青岚水库 2026-11-20 08:00，
  运行记录 `reservoir_oper#9` 原值 100 万m³；在编公报 `water_resource#9` 取 100，凭证
  `CAPV-QLAN-20261120-V1` 生效）。运行侧 `POST /cases/{id}/corrections` 提交 102 更正
  （幂等），自动派生可办理的后续核对任务 `CHK-...-CORR01`。
- **两端确认**：`POST /api/reconcile/corrections/{cid}/confirm-operation|confirm-bulletin|confirm-both`
  分别记录运行端（确认 102 复核成立）与公报端（本轮保留已锁定的 100 依据、102 转后续核对），
  `confirm-both` 在一个事务内完成。
- **一次编制只取得一份生效确认**：`POST /api/reconcile/cases/{id}/complete`
  （或通用动作 `POST /api/water_resource/9/actions` 的「完成编制」）在同一事务内消费拟稿锁定的
  唯一凭证；守卫表以 `voucher_id` 主键和 `bulletin_id` 主键保证一份凭证至多被一份回执消费、
  一份公报至多一份回执；重复完成幂等返回同一回执。8 线程并发完成的测试见
  `backend/tests/test_capacity_reconcile.py`。
- **回执三要素**：回执 `receipt` 标出 `adopted_value/adopted_text`（实际采用值，本轮为 100 万m³）、
  `period/period_label`（该时段）、`remaining_scope`（仍须补核范围：102 更正后续核对与
  下一时段 `CHK-QLAN-20261125` 的 101 万m³），并快照 `operation_basis.original_text`（运行记录原值）。
  重查：`GET /api/reconcile/bulletins/9/receipt`、`GET /api/reconcile/receipts/{id}`。
- **102 形成可办理后续核对**：`GET /api/reconcile/check-tasks` 列出台账；
  `POST /api/reconcile/check-tasks/{task_id}/handle` 办理后办结并生成该时段下一轮生效凭证
  （102 → `CAPV-...-V2`），不改变本轮回执的唯一采用值。
- **已签发公报可追溯**：种子案例 `RC-BSX-20251018`（白石溪水库，公报 `water_resource#10` 已发布，
  回执 `RCPT-2025-BSX-0001` 采纳 95 万m³，运行记录 `reservoir_oper#10` 原值 95 万m³）；
  `GET /api/reconcile/operation-records/{id}/capacity-trace` 返回运行原值、凭证版本、更正单、
  回执消费的完整时间线。
- **演示重置**：`POST /api/reconcile/reset-demo` 把核对集合、守卫表和两个模块中的场景记录恢复为初始状态。
  接口索引（含全部端点与五步剧本）见 `GET /api/reconcile`，交互式文档见 `/docs`。

### 核对一致性验证

```bash
# 领域层单元测试（含 8 线程并发消费不变量），使用临时 SQLite，不影响 runtime 数据
cd backend && .venv/bin/python tests/test_capacity_reconcile.py

# 起服务后跑 38 项 HTTP 端到端断言（脚本自带 reset，可重复执行）
cd backend && WORKBENCH_DB=/tmp/rc-e2e.sqlite3 .venv/bin/uvicorn app.main:app --port 8011 &
.venv/bin/python scripts/verify_reconcile_http.py http://127.0.0.1:8011
```

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
