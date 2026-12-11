"""安全间隔领域服务：登记本轮安全间隔阈值与适用田块，依据真实施药判定可开镰时点并开具放行凭据。

判定口径：
- 施药事实只取植保模块里同一田块的记录（已撤回的不算），按实际施药时间取最近一次；
- 相邻田块分别按各自田块编号判定，互不串用；
- 最早可开镰时点 = 最近一次实际施药时间 + 本轮限制小时数；
- 只有农技员把本轮规则确认后，才开具开镰放行凭据，现场凭凭据核对实际安排。
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.services.base import BaseModuleService

# 可执行排期：仍占着班组农时格、还没有实际开镰的状态。
SCHEDULED_STATUSES = ("待确认", "已受理")
# 已实际开镰：班组农时格已被用掉的状态。
STARTED_STATUS = "已开镰"


def parse_moment(value: Any) -> datetime | None:
    """把录入的日期时间文本解析成 datetime，支持日期、紧凑与带时区的常见写法。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    text = text.replace("T", " ").replace("/", "-")
    if text.endswith(("Z", "z")):
        text = text[:-1]
    candidates = [
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
    ]
    for fmt in candidates:
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        if fmt == "%Y-%m-%d":
            return parsed.replace(hour=0, minute=0)
        return parsed
    return None


def format_moment(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M")


class ReentryService(BaseModuleService):
    MODULE = "reentry"
    ENTITY = "安全间隔"
    OPERATION_TERM = "开具放行凭据"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "田块编号", "本轮限制小时", "最近施药时间", "最早开镰时点",
        "开镰放行凭据", "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["田块编号", "本轮限制小时"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"开具放行凭据": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # ---- 植保事实读取 ----
    def field_sprays(self, field_code: str) -> list[dict[str, Any]]:
        """同一田块的植保记录，已撤回的不计入，按施药时间倒序。"""
        rows = store_rows("pesticide")
        sprays = [
            row for row in rows
            if str(row.get("田块编号", "")).strip() == str(field_code).strip()
            and row.get("status") != "已撤回"
        ]
        sprays.sort(
            key=lambda row: parse_moment(row.get("施药日期")) or datetime.min,
            reverse=True,
        )
        return sprays

    def latest_spray(self, field_code: str) -> dict[str, Any] | None:
        return next(iter(self.field_sprays(field_code)), None)

    def active_rule(self, field_code: str) -> dict[str, Any] | None:
        """该田块当前生效（已确认并开具凭据）的最近一轮安全间隔规则。"""
        rules = [
            row for row in store_rows(self.MODULE)
            if str(row.get("田块编号", "")).strip() == str(field_code).strip()
            and row.get("status") == "已确认"
            and row.get("开镰放行凭据")
        ]
        rules.sort(key=lambda row: int(row.get("id", 0)), reverse=True)
        return next(iter(rules), None)

    def find_permit(self, permit_no: str) -> dict[str, Any] | None:
        """按开镰放行凭据号找回原始规则记录（原回执）。"""
        permit_no = str(permit_no or "").strip()
        if not permit_no:
            return None
        return next(
            (row for row in store_rows(self.MODULE)
             if str(row.get("开镰放行凭据", "")).strip() == permit_no),
            None,
        )

    # ---- 核心判定 ----
    def evaluate(self, field_code: str, limit_hours: Any = None) -> dict[str, Any]:
        """按真实施药 + 本轮阈值判定田块最早可开镰时点。

        相邻田块各自调用本方法，只用本田块的施药记录，互不串用。
        """
        field_code = str(field_code or "").strip()
        latest = self.latest_spray(field_code)
        spray_moment = parse_moment(latest.get("施药日期")) if latest else None

        hours: int | None = None
        if limit_hours not in (None, ""):
            try:
                hours = int(float(limit_hours))
            except (TypeError, ValueError):
                hours = None
        if hours is None:
            rule = self.active_rule(field_code)
            if rule:
                try:
                    hours = int(float(rule.get("本轮限制小时")))
                except (TypeError, ValueError):
                    hours = None

        earliest = (
            spray_moment + timedelta(hours=hours)
            if spray_moment is not None and hours is not None
            else None
        )
        return {
            "field_code": field_code,
            "limit_hours": hours,
            "latest_spray_time": format_moment(spray_moment) if spray_moment else None,
            "latest_spray_id": latest.get("id") if latest else None,
            "earliest_open_time": format_moment(earliest) if earliest else None,
            "has_spray_record": spray_moment is not None,
        }

    def can_open(self, field_code: str, planned_moment: Any) -> tuple[bool, dict[str, Any]]:
        """现场核对：计划实际开镰时间不得早于最早可开镰时点。"""
        verdict = self.evaluate(field_code)
        earliest = parse_moment(verdict["earliest_open_time"])
        planned = parse_moment(planned_moment)
        if planned is None:
            verdict["allowed"] = False
            verdict["reason"] = "实际开镰时间格式无法核验"
            return False, verdict
        if earliest is None:
            verdict["allowed"] = True
            verdict["reason"] = "本田块无安全间隔限制或无施药记录"
            return True, verdict
        verdict["allowed"] = planned >= earliest
        verdict["reason"] = (
            "满足安全间隔，可开镰"
            if verdict["allowed"]
            else f"安全间隔不足：实际开镰 {format_moment(planned)} 早于最早时点 {verdict['earliest_open_time']}"
        )
        return verdict["allowed"], verdict

    # ---- 动作：开具放行凭据 ----
    def _run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = self._require(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        if action == "开具放行凭据":
            try:
                hours = int(float(entry.get("本轮限制小时")))
                if hours < 0:
                    raise ValueError
            except (TypeError, ValueError):
                return None, "本轮限制小时必须是非负整数，无法核验安全间隔"
            field_code = str(entry.get("田块编号", "")).strip()
            verdict = self.evaluate(field_code, hours)
            permit_no = f"REL-{entry_id:04d}-{field_code}"
            entry["本轮限制小时"] = str(hours)
            entry["最近施药时间"] = verdict["latest_spray_time"] or ""
            entry["最早开镰时点"] = verdict["earliest_open_time"] or ""
            entry["开镰放行凭据"] = permit_no
            entry["status"] = "已确认"
            entry["pending"] = False
            entry["abnormal"] = False
            return entry, (
                f"开镰放行凭据 {permit_no} 已开具，{field_code} 最早开镰时点 "
                f"{entry['最早开镰时点'] or '无限制'}"
            )

        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    def _require(self, entry_id: int) -> dict[str, Any] | None:
        from app.store import store
        return store.find(self.MODULE, entry_id)


def store_rows(module: str) -> list[dict[str, Any]]:
    from app.store import store
    return store.rows(module)
