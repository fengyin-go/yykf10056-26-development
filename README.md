# 农田托管调度台

农技员编排托管田块、分配农机与作业时序，各方签收农事后按统一作业计划执行。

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
| 田块登记 | `field` | 田块 | 田块编号、面积亩、土壤类型 |
| 农时编排 | `season` | 农时 | 农时名称、起止日期、作物类型 |
| 农机调度 | `machine` | 农机 | 农机编号、农机类型、驾驶员 |
| 作业通知 | `task` | 作业单 | 作业日期、作业类型、田块编号 |
| 耕耘记录 | `tillage` | 耕耘记录 | 作业日期、耕地深度、旋耕次数 |
| 播种记录 | `seed` | 播种记录 | 播种日期、种子品种、播种量斤 |
| 灌溉安排 | `irrigate` | 灌溉安排 | 灌溉日期、灌溉方式、水量方 |
| 施肥记录 | `fertilize` | 施肥记录 | 施肥日期、肥料种类、用量公斤 |
| 植保记录 | `pesticide` | 植保记录 | 施药日期、田块编号、药剂名称、用量毫升 |
| 安全间隔 | `reentry` | 安全间隔 | 田块编号、本轮限制小时、最早开镰时点、开镰放行凭据 |
| 收获安排 | `harvest` | 收获安排 | 收获日期、田块编号、作业班组、开镰放行凭据、实际开镰时间、实收产量 |
| 烘干批次 | `drying` | 烘干批次 | 批次编号、进粮日期、水分率 |
| 仓储记录 | `storage` | 仓储记录 | 入库日期、仓号柜号、入库重量 |
| 品质检测 | `quality` | 品质检测 | 检测日期、样本编号、检测项目 |
| 变更签收 | `change` | 变更单 | 变更事项、影响田块、生效日期 |
| 田管进度 | `progress` | 田管进度 | 田块编号、当前阶段、完成率 |
| 农事笔记 | `note` | 农事笔记 | 记录日期、田块编号、观察内容 |
| 农技交接 | `handover` | 交接单 | 交出人员、接班农技、遗留事项 |
| 季末计划 | `seasonplan` | 季末计划 | 季度名称、耕种方案、植保方案 |
| 产量记录 | `cropyield` | 产量记录 | 田块编号、实收产量、亩产公斤 |
| 测土配方 | `soil` | 测土配方 | 采样日期、氮含量、磷含量 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 安全间隔与开镰调度

- 植保记录按「田块编号 + 实际施药时间」落账，已撤回的植保记录不计入施药事实；
  相邻田块各自独立判定，不互相串用施药记录。
- 安全间隔（`reentry`）登记本轮限制小时与适用田块，动作「开具放行凭据」按
  最近一次实际施药时间 + 限制小时算出最早可开镰时点，生成开镰放行凭据号。
- 收获安排状态流：`草稿 → 待确认 → 已受理 →（待改期）→ 已开镰 → 已确认`。
  - 「受理申请」校验班组农时格（作业班组 + 收获日期），一格农时只允许一条可执行排期；
    受理后保留「受理资格」。
  - 「实际开镰」必须带开镰放行凭据并核验田块一致、实际开镰时间不早于最早时点；
    补记的实际施药使间隔不足时不能登记新的实际开镰，原申请保持已受理资格，可改期或重新排队。
  - 「改期处理」登记等待新安排/重新排队并释放农时格，受理资格仍保留。
  - 已实际开镰的记录幂等：重复提交只回实际那次的实收量和原作业时点，可用原登记编号
    经 `GET /api/business/harvest-receipt/{回执号}` 找回。
- 跨模块查询：`/api/business/reentry-check`、`/api/business/harvest-slot`、
  `/api/business/harvest-schedule/{田块编号}`、`/api/business/harvest-receipt/{回执号}`。
