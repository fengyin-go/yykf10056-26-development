"""植保记录领域服务：登记实际施药时间，供安全间隔判定读取同田块施药事实。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class PesticideService(BaseModuleService):
    MODULE = "pesticide"
    ENTITY = "植保记录"
    OPERATION_TERM = "确认植保"
    ACTION_HOLD = None
    LIST_FIELDS = ["施药日期", "田块编号", "药剂名称", "用量毫升", "防治对象", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["施药日期", "药剂名称", "用量毫升"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认植保": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def suggest_residue_check(self, pesticide_id: int) -> dict:
        """农药喷洒 → 质检生成：喷药后建议生成药残检测项。"""
        from app.store import store
        pest = store.find(self.MODULE, pesticide_id)
        if not pest:
            return {"ok": False, "error": f"植保记录 {pesticide_id} 不存在"}
        qualities = store.rows("quality")
        existing = [q for q in qualities if pest.get("药剂名称", "") in (q.get("登记编号", ""))]
        return {
            "ok": True,
            "spray_date": pest.get("施药日期"),
            "field_code": pest.get("田块编号"),
            "pesticide_name": pest.get("药剂名称"),
            "target": pest.get("防治对象"),
            "check_items": ["农药残留安全检测", "施药量合规检测"],
            "existing_quality_count": len(existing),
        }

    def field_sprays(self, field_code: str) -> list[dict]:
        """同一田块的植保记录（已撤回的不计入），按施药时间倒序。"""
        from app.store import store
        rows = [
            row for row in store.rows(self.MODULE)
            if str(row.get("田块编号", "")).strip() == str(field_code).strip()
            and row.get("status") != "已撤回"
        ]
        from app.services.reentry import parse_moment
        from datetime import datetime
        rows.sort(
            key=lambda row: parse_moment(row.get("施药日期")) or datetime.min,
            reverse=True,
        )
        return rows
