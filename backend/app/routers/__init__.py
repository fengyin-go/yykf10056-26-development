"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import business, resource

# 跨模块固定路径（/api/business/...）必须先注册，否则会被 /api/{module}/{entry_id} 抢占。
ROUTERS = [business, resource]
