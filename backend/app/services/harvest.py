"""收获安排领域服务。

在通用登记/状态骨架之外实现开镰调度规则：
1. 实际开镰必须凭开镰放行凭据办理，且实际开镰时间不得早于安全间隔判定的最早时点；
   补记的实际施药使间隔不足时，新的实际开镰登记会被拦下。
2. 一格班组农时（作业班组 + 收获日期）只允许一条可执行排期；已受理的原收割申请保留
   受理资格，改期后才让出农时格，其他田块才能接到这一格。
3. 已经实际开过镰的记录按原回执幂等处理：重复提交只回实际那次的实收量与作业时点。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.reentry import (
    SCHEDULED_STATUSES,
    STARTED_STATUS,
    ReentryService,
    format_moment,
    parse_moment,
)


class HarvestService(BaseModuleService):
    MODULE = "harvest"
    ENTITY = "收获安排"
    OPERATION_TERM = "确认收获"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "收获日期", "田块编号", "作业班组", "开镰放行凭据", "实际开镰时间",
        "实收产量", "预计产量", "收割方式", "运输车辆", "登记编号", "负责人",
        "生效版本", "改期方式", "受理资格", "备注说明",
    ]
    REQUIRED_FIELDS = ["收获日期", "预计产量", "收割方式"]
    STATUS_ORDER = ["草稿", "待确认", "已受理", "待改期", STARTED_STATUS, "已确认", "已撤回"]
    ACTION_RULES = {
        "提交确认": "待确认",
        "受理申请": "已受理",
        "改期处理": "待改期",
        "实际开镰": STARTED_STATUS,
        "确认收获": "已确认",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]

    def __init__(self) -> None:
        self.reentry = ReentryService()

    # ---- 班组农时格 ----
    def slot_key(self, entry: dict[str, Any]) -> tuple[str, str] | None:
        crew = str(entry.get("作业班组", "")).strip()
        day = str(entry.get("收获日期", "")).strip()
        if not crew or not day:
            return None
        return crew, day

    def slot_claimants(self, crew: str, day: str) -> list[dict[str, Any]]:
        """同一班组同一天仍可执行（占格）的排期，不含已开镰/待改期/撤回。"""
        from app.store import store
        return [
            row for row in store.rows(self.MODULE)
            if str(row.get("作业班组", "")).strip() == str(crew).strip()
            and str(row.get("收获日期", "")).strip() == str(day).strip()
            and row.get("status") in SCHEDULED_STATUSES
        ]

    # ---- 动作 ----
    def _run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        from app.store import store
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        values = values or {}

        if action == "受理申请":
            return self._accept(entry)
        if action == "实际开镰":
            return self._start(entry, values)
        if action == "改期处理":
            return self._reschedule(entry, values)

        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    def _accept(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        if entry.get("status") in (STARTED_STATUS, "已撤回"):
            return None, f"当前状态 {entry.get('status')} 不能受理收割申请"
        field_code = str(entry.get("田块编号", "")).strip()
        crew = str(entry.get("作业班组", "")).strip()
        if not field_code:
            return None, "缺少田块编号，无法受理收割申请"
        if not crew:
            return None, "缺少作业班组，无法排入班组农时"
        slot = self.slot_key(entry)
        if slot:
            blockers = [row for row in self.slot_claimants(*slot) if row["id"] != entry["id"]]
            if blockers:
                other = blockers[0]
                return None, (
                    f"班组农时格 {crew}/{entry.get('收获日期')} 已有可执行排期"
                    f"（{self.ENTITY} {other['id']}，田块 {other.get('田块编号')}），不能重复受理"
                )
        entry["status"] = "已受理"
        entry["pending"] = True
        entry["abnormal"] = False
        entry["受理资格"] = "保留"
        return entry, (
            f"田块 {field_code} 的收割申请已受理，班组 {crew} 农时格 {entry.get('收获日期')} 已占用"
        )

    def _start(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        # 幂等：故障前确实开过镰的，重复提交只回实际那次的回执（实收量与原作业时点）。
        if entry.get("status") == STARTED_STATUS:
            return entry, (
                f"田块 {entry.get('田块编号')} 已实际开镰，原回执 {entry.get('登记编号')}："
                f"实际开镰时间 {entry.get('实际开镰时间')}，实收量 {entry.get('实收产量')} 斤"
            )
        if entry.get("status") not in ("待确认", "已受理"):
            return None, f"当前状态 {entry.get('status')} 不能办理实际开镰，请先受理收割申请"

        field_code = str(entry.get("田块编号", "")).strip()
        crew = str(entry.get("作业班组", "")).strip()
        permit_no = str(values.get("开镰放行凭据") or entry.get("开镰放行凭据") or "").strip()
        actual_time = values.get("实际开镰时间") or entry.get("实际开镰时间") or entry.get("收获日期")
        actual_yield = values.get("实收产量")
        if actual_yield in (None, ""):
            actual_yield = entry.get("实收产量")

        if not field_code:
            return None, "缺少田块编号，无法办理实际开镰"
        if not crew:
            return None, "缺少作业班组，无法核对班组农时格"
        if not permit_no:
            return None, "缺少开镰放行凭据，不能办理实际开镰"

        permit = self.reentry.find_permit(permit_no)
        if permit is None:
            return None, f"开镰放行凭据 {permit_no} 查无记录，现场核对不通过"
        if str(permit.get("田块编号", "")).strip() != field_code:
            return None, (
                f"开镰放行凭据 {permit_no} 属于田块 {permit.get('田块编号')}，"
                f"与本安排田块 {field_code} 不一致"
            )

        allowed, verdict = self.reentry.can_open(field_code, actual_time)
        if not allowed:
            entry["abnormal"] = True
            entry["最近核验结果"] = verdict.get("reason")
            return None, (
                f"安全间隔判定不通过，不能登记新的实际开镰：{verdict.get('reason')}；"
                f"原收割申请 {entry.get('登记编号')} 保持已受理资格，请改期或重新排队"
            )

        slot = self.slot_key(entry)
        if slot:
            blockers = [row for row in self.slot_claimants(*slot) if row["id"] != entry["id"]]
            if blockers:
                other = blockers[0]
                return None, (
                    f"班组农时格 {crew}/{entry.get('收获日期')} 已被 {self.ENTITY} {other['id']}"
                    f"（田块 {other.get('田块编号')}）占用，一格农时只允许一条可执行排期"
                )

        entry["开镰放行凭据"] = permit_no
        entry["实际开镰时间"] = verdict_planned_text(actual_time)
        if actual_yield not in (None, ""):
            entry["实收产量"] = str(actual_yield)
        entry["status"] = STARTED_STATUS
        entry["pending"] = False
        entry["abnormal"] = False
        entry["受理资格"] = "已用"
        entry["最近核验结果"] = verdict.get("reason")
        return entry, (
            f"田块 {field_code} 凭 {permit_no} 已实际开镰（{entry['实际开镰时间']}），"
            f"班组 {crew} 农时格已执行"
        )

    def _reschedule(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        if entry.get("status") == STARTED_STATUS:
            return None, "该安排已实际开镰，不能再改期"
        mode = str(values.get("改期方式") or "等待新安排").strip()
        if mode not in ("等待新安排", "重新排队"):
            mode = "等待新安排"
        new_day = values.get("新收获日期")
        if new_day:
            entry["收获日期"] = str(new_day).strip()
        entry["改期方式"] = mode
        entry["status"] = "待改期"
        entry["pending"] = True
        entry["abnormal"] = False
        # 已受理资格继续保留，现场仍能认出这是受理过的原申请；状态让出班组农时格。
        entry["受理资格"] = "保留"
        return entry, (
            f"原收割申请 {entry.get('登记编号')}（田块 {entry.get('田块编号')}）已转为待改期，"
            f"处理方式：{mode}，已受理资格保留，原班组农时格已释放"
        )

    # ---- 查询 ----
    def field_schedule(self, field_code: str) -> dict[str, Any]:
        """查询田块收割申请当前处于等新安排还是重新排队，以及班组保留的受理资格。"""
        from app.store import store
        field_code = str(field_code or "").strip()
        rows = [
            row for row in store.rows(self.MODULE)
            if str(row.get("田块编号", "")).strip() == field_code
        ]
        rows.sort(key=lambda row: int(row.get("id", 0)))
        return {
            "ok": True,
            "field_code": field_code,
            "applications": [
                {
                    "harvest_id": row["id"],
                    "receipt_no": row.get("登记编号"),
                    "status": row.get("status"),
                    "crew": row.get("作业班组"),
                    "harvest_date": row.get("收获日期"),
                    "reschedule_mode": row.get("改期方式"),
                    "accepted_qualification": row.get("受理资格"),
                    "permit_no": row.get("开镰放行凭据"),
                    "actual_open_time": row.get("实际开镰时间"),
                    "actual_yield": row.get("实收产量"),
                }
                for row in rows
            ],
        }

    def find_by_receipt(self, receipt_no: str) -> dict[str, Any] | None:
        """按原回执（登记编号）找回实际开镰的实收量与原作业时点。"""
        from app.store import store
        receipt_no = str(receipt_no or "").strip()
        if not receipt_no:
            return None
        return next(
            (row for row in store.rows(self.MODULE)
             if str(row.get("登记编号", "")).strip() == receipt_no),
            None,
        )

    def to_storage_entry(self, harvest_id: int) -> dict:
        """收割完成 → 仓储入库建议：生成入库建议信息。"""
        from app.store import store
        harvest = store.find(self.MODULE, harvest_id)
        if not harvest:
            return {"ok": False, "error": f"收获安排 {harvest_id} 不存在"}
        storages = store.rows("storage")
        running = [s for s in storages if s.get("status") == "待确认"]
        return {
            "ok": True,
            "harvest_date": harvest.get("收获日期"),
            "expected_yield": harvest.get("预计产量"),
            "actual_yield": harvest.get("实收产量"),
            "actual_open_time": harvest.get("实际开镰时间"),
            "method": harvest.get("收割方式"),
            "storage_pending": len(running),
            "suggest_entry": {
                "入库日期": harvest.get("收获日期"),
                "入库重量": harvest.get("实收产量") or harvest.get("预计产量"),
                "品质等级": "待检测",
            },
        }


def verdict_planned_text(value: Any) -> str:
    moment = parse_moment(value)
    return format_moment(moment) if moment else str(value)
