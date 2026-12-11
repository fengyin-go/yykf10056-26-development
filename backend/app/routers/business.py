"""跨模块业务链路 API：串联多个农事领域服务。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.services import SERVICES

router = APIRouter(prefix="/api/business", tags=["跨模块业务"])


@router.get("/field-soil/{field_id}")
def field_to_soil(field_id: int):
    """地块登记 → 土壤检测匹配"""
    svc = SERVICES.get("field")
    if not svc:
        raise HTTPException(500, "field 服务未就绪")
    result = svc.match_soil_data(field_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "匹配失败"))
    return result


@router.get("/field-water/{field_id}")
def field_water_sources(field_id: int):
    """地块 → 灌溉水源匹配"""
    svc = SERVICES.get("field")
    if not svc:
        raise HTTPException(500, "field 服务未就绪")
    result = svc.match_water_sources(field_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "匹配失败"))
    return result


@router.get("/seed-seaplan/{seed_id}")
def seed_to_seasonplan(seed_id: int):
    """种子选型 → 种植计划关联"""
    svc = SERVICES.get("seed")
    if not svc:
        raise HTTPException(500, "seed 服务未就绪")
    result = svc.relate_seasonplan(seed_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "关联失败"))
    return result


@router.get("/fertilize-quality/{fertilize_id}")
def fertilize_to_quality(fertilize_id: int):
    """施肥执行 → 质检建议"""
    svc = SERVICES.get("fertilize")
    if not svc:
        raise HTTPException(500, "fertilize 服务未就绪")
    result = svc.suggest_quality_check(fertilize_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "生成失败"))
    return result


@router.get("/pesticide-quality/{pesticide_id}")
def pesticide_to_quality(pesticide_id: int):
    """农药喷洒 → 药残检测建议"""
    svc = SERVICES.get("pesticide")
    if not svc:
        raise HTTPException(500, "pesticide 服务未就绪")
    result = svc.suggest_residue_check(pesticide_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "生成失败"))
    return result


@router.get("/harvest-storage/{harvest_id}")
def harvest_to_storage(harvest_id: int):
    """收割完成 → 仓储入库建议"""
    svc = SERVICES.get("harvest")
    if not svc:
        raise HTTPException(500, "harvest 服务未就绪")
    result = svc.to_storage_entry(harvest_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "生成失败"))
    return result


@router.get("/drying-quality/{batch_id}")
def drying_to_quality(batch_id: int):
    """烘干完成 → 水分质检建议"""
    svc = SERVICES.get("drying")
    if not svc:
        raise HTTPException(500, "drying 服务未就绪")
    result = svc.suggest_moisture_check(batch_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "生成失败"))
    return result


@router.get("/task-machine/{task_id}")
def task_to_machine(task_id: int):
    """任务调度 → 农机调配"""
    svc = SERVICES.get("task")
    if not svc:
        raise HTTPException(500, "task 服务未就绪")
    result = svc.match_machine(task_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "匹配失败"))
    return result


@router.get("/change-hold-plan")
def change_hold_plan():
    """变更签收 → 种植计划 action_hold 阻塞检查"""
    svc = SERVICES.get("change")
    if not svc:
        raise HTTPException(500, "change 服务未就绪")
    return svc.check_hold_plan()


@router.get("/progress-dashboard")
def progress_dashboard():
    """进度看板 → 汇总所有模块状态"""
    svc = SERVICES.get("progress")
    if not svc:
        raise HTTPException(500, "progress 服务未就绪")
    return svc.aggregate_all_modules()


@router.get("/handover-freeze")
def handover_freeze():
    """农事交接 → 冻结未完成项"""
    svc = SERVICES.get("handover")
    if not svc:
        raise HTTPException(500, "handover 服务未就绪")
    return svc.freeze_incomplete()


@router.get("/reentry-check")
def reentry_check(field_code: str = Query(..., description="田块编号"),
                  limit_hours: int | None = Query(default=None, description="本轮限制小时")):
    """安全间隔判定：按同田块真实施药计算最早可开镰时点，供现场核对实际安排。"""
    svc = SERVICES.get("reentry")
    if not svc:
        raise HTTPException(500, "reentry 服务未就绪")
    verdict = svc.evaluate(field_code, limit_hours)
    verdict["ok"] = True
    return verdict


@router.get("/harvest-schedule/{field_code}")
def harvest_schedule(field_code: str):
    """收割申请去向：查田块接下来是等新安排还是重新排队，以及班组保留的受理资格。"""
    svc = SERVICES.get("harvest")
    if not svc:
        raise HTTPException(500, "harvest 服务未就绪")
    result = svc.field_schedule(field_code)
    if not result["applications"]:
        raise HTTPException(404, f"田块 {field_code} 暂无收割申请")
    return result


@router.get("/harvest-receipt/{receipt_no}")
def harvest_receipt(receipt_no: str):
    """按原回执找回实际开镰的实收量与原作业时点。"""
    svc = SERVICES.get("harvest")
    if not svc:
        raise HTTPException(500, "harvest 服务未就绪")
    row = svc.find_by_receipt(receipt_no)
    if row is None:
        raise HTTPException(404, f"回执 {receipt_no} 查无收获安排")
    return {
        "ok": True,
        "receipt_no": receipt_no,
        "harvest_id": row.get("id"),
        "field_code": row.get("田块编号"),
        "status": row.get("status"),
        "actual_open_time": row.get("实际开镰时间"),
        "actual_yield": row.get("实收产量"),
        "permit_no": row.get("开镰放行凭据"),
    }


@router.get("/harvest-slot")
def harvest_slot(crew: str = Query(..., description="作业班组"),
                 day: str = Query(..., description="收获日期")):
    """班组农时格占用查询：一格农时只应有一条可执行排期。"""
    svc = SERVICES.get("harvest")
    if not svc:
        raise HTTPException(500, "harvest 服务未就绪")
    claimants = svc.slot_claimants(crew, day)
    return {
        "ok": True,
        "crew": crew,
        "day": day,
        "available": len(claimants) == 0,
        "claimants": [
            {
                "harvest_id": row.get("id"),
                "field_code": row.get("田块编号"),
                "status": row.get("status"),
                "receipt_no": row.get("登记编号"),
            }
            for row in claimants
        ],
    }