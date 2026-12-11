"""安全间隔 + 收获开镰调度全链路验收脚本（独立临时库，不污染运行数据）。"""
import os
import sys
import tempfile

tmpdir = tempfile.mkdtemp(prefix="wb-accept-")
os.environ["WORKBENCH_DB"] = os.path.join(tmpdir, "accept.sqlite3")
sys.path.insert(0, "/workspace/backend")

from fastapi import HTTPException  # noqa: E402

from app.routers import business  # noqa: E402
from app.services import SERVICES  # noqa: E402

harvest = SERVICES["harvest"]
reentry = SERVICES["reentry"]
pesticide = SERVICES["pesticide"]


def http_json(call):
    try:
        return call()
    except HTTPException as exc:
        return {"_status": exc.status_code, "_detail": exc.detail}

JIA = "FIEL-甲"
YI = "FIEL-乙"
CREW = "班组一"
DAY9 = "2026-12-09"
DAY10 = "2026-12-10"

failures = []


def check(name, cond, detail=""):
    status = "PASS" if cond else "FAIL"
    print(f"[{status}] {name} {detail}")
    if not cond:
        failures.append(name)


def create(module, values):
    entry, missing = SERVICES[module].create_entry(values)
    assert not missing, f"{module} 缺字段 {missing}"
    return entry


def act(module, entry_id, action, values=None):
    return SERVICES[module].run_action(entry_id, action, values or {})


# ---------- 1. 甲田原收割申请：9 日 08:00，班组一，已受理未开镰 ----------
jia_app = create("harvest", {
    "收获日期": DAY9, "田块编号": JIA, "作业班组": CREW,
    "预计产量": "100", "收割方式": "机收", "登记编号": "HARV-JIA-1",
})
entry, msg = act("harvest", jia_app["id"], "受理申请")
check("1.甲田申请受理成功", entry is not None and entry["status"] == "已受理", msg)
check("1.受理资格保留", entry and entry.get("受理资格") == "保留")

# ---------- 2. 乙田同时来约 9 日班组一最后一格 → 一格只允许一条可执行排期 ----------
yi_app = create("harvest", {
    "收获日期": DAY9, "田块编号": YI, "作业班组": CREW,
    "预计产量": "80", "收割方式": "机收", "登记编号": "HARV-YI-1",
})
entry, msg = act("harvest", yi_app["id"], "受理申请")
check("2.乙田同格受理被拒", entry is None, msg)

# ---------- 3. 植保迟到补报：甲田实际施药 6 日 08:00 ----------
spray = create("pesticide", {
    "施药日期": "2026-12-06 08:00", "田块编号": JIA,
    "药剂名称": "杀虫剂A", "用量毫升": "500", "登记编号": "PEST-JIA-1",
})
act("pesticide", spray["id"], "确认植保")
verdict = reentry.evaluate(JIA)
check("3.读到甲田最近施药 6 日 08:00", verdict["latest_spray_time"] == "2026-12-06 08:00", str(verdict))

# ---------- 4. 本轮限制 96 小时 → 最早开镰 10 日 08:00，开具放行凭据 ----------
rule = create("reentry", {
    "田块编号": JIA, "本轮限制小时": "96", "登记编号": "REEN-JIA-1",
})
entry, msg = act("reentry", rule["id"], "开具放行凭据")
check("4.凭据已开具", entry is not None and entry["status"] == "已确认", msg)
check("4.最早开镰=10日08:00", entry and entry["最早开镰时点"] == "2026-12-10 08:00",
      entry["最早开镰时点"] if entry else "")
permit_jia = entry["开镰放行凭据"]

# ---------- 5. 无凭据 / 间隔不足，9 日 08:00 的实际开镰必须被拦 ----------
entry, msg = act("harvest", jia_app["id"], "实际开镰", {
    "实际开镰时间": "2026-12-09 08:00", "实收产量": "20",
})
check("5.无凭据开镰被拦", entry is None, msg)

entry, msg = act("harvest", jia_app["id"], "实际开镰", {
    "开镰放行凭据": permit_jia, "实际开镰时间": "2026-12-09 08:00", "实收产量": "20",
})
check("5.间隔不足开镰被拦", entry is None, msg)
jia_now = harvest.get_entry(jia_app["id"])
check("5.原申请仍是已受理且资格保留",
      jia_now["status"] == "已受理" and jia_now.get("受理资格") == "保留", str(jia_now["status"]))

# ---------- 6. 甲田改期（等待新安排），释放班组农时格 ----------
entry, msg = act("harvest", jia_app["id"], "改期处理", {"改期方式": "等待新安排"})
check("6.甲田转待改期", entry is not None and entry["status"] == "待改期", msg)
check("6.改期方式=等待新安排且资格保留",
      entry["改期方式"] == "等待新安排" and entry["受理资格"] == "保留")

slot = http_json(lambda: business.harvest_slot(crew=CREW, day=DAY9))
check("6.9日班组一格已释放", slot["available"] is True and slot["claimants"] == [], str(slot))

# ---------- 7. 乙田接到这一格：乙田无本田施药冲突 ----------
entry, msg = act("harvest", yi_app["id"], "受理申请")
check("7.乙田成功接到9日格", entry is not None and entry["status"] == "已受理", msg)

rule_yi = create("reentry", {"田块编号": YI, "本轮限制小时": "96", "登记编号": "REEN-YI-1"})
entry_yi_rule, _ = act("reentry", rule_yi["id"], "开具放行凭据")
check("7.乙田无施药记录→无间隔限制", entry_yi_rule["最早开镰时点"] == "", str(entry_yi_rule))
permit_yi = entry_yi_rule["开镰放行凭据"]

entry, msg = act("harvest", yi_app["id"], "实际开镰", {
    "开镰放行凭据": permit_yi, "实际开镰时间": "2026-12-09 08:00", "实收产量": "60",
})
check("7.乙田9日实际开镰成功", entry is not None and entry["status"] == "已开镰", msg)

# 相邻田块独立：给乙田补一条施药，不影响甲田判定
create("pesticide", {
    "施药日期": "2026-12-08 08:00", "田块编号": YI,
    "药剂名称": "杀虫剂B", "用量毫升": "300", "登记编号": "PEST-YI-1",
})
verdict_jia = reentry.evaluate(JIA)
check("7.相邻田块施药不串用甲田判定", verdict_jia["latest_spray_time"] == "2026-12-06 08:00")

# ---------- 8. 甲田下次怎么办：查得到等新安排，再重新排 10 日的队 ----------
sched = http_json(lambda: business.harvest_schedule(JIA))
jia_line = next(a for a in sched["applications"] if a["harvest_id"] == jia_app["id"])
check("8.查得到甲田=等待新安排+资格保留",
      jia_line["reschedule_mode"] == "等待新安排"
      and jia_line["accepted_qualification"] == "保留"
      and jia_line["status"] == "待改期", str(jia_line))

jia_new = create("harvest", {
    "收获日期": DAY10, "田块编号": JIA, "作业班组": CREW,
    "预计产量": "100", "收割方式": "机收", "登记编号": "HARV-JIA-2",
})
entry, msg = act("harvest", jia_new["id"], "受理申请")
check("8.甲田10日新申请受理", entry is not None and entry["status"] == "已受理", msg)

# 10 日 07:59 仍不足，08:00 整刚好满足
entry, msg = act("harvest", jia_new["id"], "实际开镰", {
    "开镰放行凭据": permit_jia, "实际开镰时间": "2026-12-10 07:59", "实收产量": "20",
})
check("8.10日07:59仍被拦", entry is None, msg)
entry, msg = act("harvest", jia_new["id"], "实际开镰", {
    "开镰放行凭据": permit_jia, "实际开镰时间": "2026-12-10 08:00", "实收产量": "20",
})
check("8.甲田10日08:00实际开镰成功", entry is not None and entry["status"] == "已开镰", msg)

# ---------- 9. 幂等：故障前已开镰，重复提交只回实际那次的 20 斤 ----------
entry, msg = act("harvest", jia_new["id"], "实际开镰", {
    "开镰放行凭据": permit_jia, "实际开镰时间": "2026-12-11 09:00", "实收产量": "999",
})
check("9.重复开镰幂等返回原回执", entry is not None and "20" in msg and entry["实收产量"] == "20", msg)
check("9.原作业时点未被覆盖", entry["实际开镰时间"] == "2026-12-10 08:00", entry["实际开镰时间"])
receipt = http_json(lambda: business.harvest_receipt("HARV-JIA-2"))
check("9.按原回执找回20斤与原时点",
      receipt["actual_yield"] == "20" and receipt["actual_open_time"] == "2026-12-10 08:00", str(receipt))

# ---------- 10. 补记施药使间隔不足：另一田块先开凭据后补药，新开镰被拦 ----------
bing = "FIEL-丙"
rule_b = create("reentry", {"田块编号": bing, "本轮限制小时": "48", "登记编号": "REEN-BING-1"})
rb, _ = act("reentry", rule_b["id"], "开具放行凭据")
app_b = create("harvest", {
    "收获日期": DAY10, "田块编号": bing, "作业班组": "班组二",
    "预计产量": "50", "收割方式": "机收", "登记编号": "HARV-BING-1",
})
act("harvest", app_b["id"], "受理申请")
# 植保迟到补报：9 日 12:00 施药 → 最早 11 日 12:00
spray_b = create("pesticide", {
    "施药日期": "2026-12-09 12:00", "田块编号": bing,
    "药剂名称": "杀虫剂C", "用量毫升": "200", "登记编号": "PEST-BING-1",
})
act("pesticide", spray_b["id"], "确认植保")
check("10.补药后重新判定最早=11日12:00",
      reentry.evaluate(bing)["earliest_open_time"] == "2026-12-11 12:00")
entry, msg = act("harvest", app_b["id"], "实际开镰", {
    "开镰放行凭据": rb["开镰放行凭据"], "实际开镰时间": "2026-12-10 08:00",
})
check("10.补记施药致间隔不足，新开镰被拦", entry is None, msg)

# ---------- 11. 重新排队模式与凭据串田核对 ----------
entry, msg = act("harvest", app_b["id"], "改期处理", {"改期方式": "重新排队"})
check("11.重新排队登记", entry["改期方式"] == "重新排队" and entry["受理资格"] == "保留", msg)
entry, msg = act("harvest", app_b["id"], "受理申请")  # 重新排队后再次受理
check("11.重新排队后可再次受理", entry is not None and entry["status"] == "已受理", msg)
entry, msg = act("harvest", app_b["id"], "实际开镰", {
    "开镰放行凭据": permit_jia, "实际开镰时间": "2026-12-11 12:00",
})
check("11.凭据串田被拒", entry is None, msg)

# ---------- 12. HTTP 层：安全间隔判定接口 ----------
http = http_json(lambda: business.reentry_check(field_code=JIA, limit_hours=96))
check("12.HTTP安全间隔判定", http["earliest_open_time"] == "2026-12-10 08:00", str(http))

print()
if failures:
    print(f"验收失败 {len(failures)} 项：{failures}")
    sys.exit(1)
print("全部验收通过")
