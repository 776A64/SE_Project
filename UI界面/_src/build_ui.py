# -*- coding: utf-8 -*-
"""Generate high-fidelity HTML mockups and render them with wkhtmltoimage."""
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "_src"

CSS = r"""
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body {
  width: 1440px; height: 900px; overflow: hidden;
  font-family: "Microsoft YaHei", "PingFang SC", "Noto Sans SC", sans-serif;
  background: #f4f6fb; color: #0f172a;
}
.app { position: relative; width: 1440px; height: 900px; overflow: hidden; }
.sidebar {
  position: absolute; left: 0; top: 0; width: 220px; height: 900px;
  background: #0f172a; color: #fff;
}
.brand { position: absolute; left: 24px; top: 26px; height: 34px; }
.logo {
  position: absolute; left: 0; top: 0; width: 32px; height: 32px; border-radius: 10px;
  background: #ff5a3c; color: #fff; text-align: center; line-height: 32px;
  font-size: 17px; font-weight: 800;
}
.brand-name { position: absolute; left: 44px; top: 1px; font-size: 20px; font-weight: 800; letter-spacing: 1px; white-space: nowrap; }
.brand-name span { color: #ff7a63; }
.role-pill {
  position: absolute; left: 20px; top: 78px; width: 180px; height: 30px;
  line-height: 30px; padding-left: 12px; border-radius: 8px;
  background: #1b253a; color: #cbd5e1; font-size: 12px;
}
.role-pill i { display: inline-block; width: 6px; height: 6px; border-radius: 50%; background: #ff5a3c; margin-right: 7px; vertical-align: 1px; }
.menu { position: absolute; left: 14px; top: 126px; width: 192px; }
.item {
  position: relative; height: 44px; line-height: 44px; padding-left: 16px;
  border-radius: 11px; color: #9aa6ba; font-size: 13px; margin-bottom: 4px;
}
.item.active { background: #1e2a42; color: #fff; font-weight: 700; }
.item-dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; background: #3b4a63; margin-right: 12px; vertical-align: 1px; }
.item.active .item-dot { background: #ff5a3c; }
.item .count {
  position: absolute; right: 12px; top: 12px; height: 20px; line-height: 20px;
  padding: 0 7px; border-radius: 10px; background: #ff5a3c; color: #fff;
  font-size: 10px; font-weight: 700;
}
.sidebar-note {
  position: absolute; left: 20px; top: 560px; width: 180px; padding: 14px;
  border-radius: 12px; background: #151f33; color: #8e9bb0; font-size: 11px; line-height: 1.7;
}
.sidebar-note b { color: #e2e8f0; display: block; margin-bottom: 4px; font-size: 12px; }
.profile { position: absolute; left: 18px; bottom: 24px; width: 184px; height: 48px; }
.avatar {
  position: absolute; left: 0; top: 6px; width: 36px; height: 36px; border-radius: 50%;
  background: #ff5a3c; color: #fff; text-align: center; line-height: 36px;
  font-size: 13px; font-weight: 700;
}
.profile .pname { position: absolute; left: 48px; top: 7px; color: #fff; font-size: 13px; font-weight: 700; }
.profile .prole { position: absolute; left: 48px; top: 25px; color: #7f8ba1; font-size: 11px; }
.main { position: absolute; left: 220px; top: 0; width: 1220px; height: 900px; }
.topbar {
  position: absolute; left: 0; top: 0; width: 1220px; height: 70px;
  background: #fff; border-bottom: 1px solid #e8ecf3;
}
.search {
  position: absolute; left: 26px; top: 16px; width: 390px; height: 38px;
  line-height: 38px; padding-left: 18px; border-radius: 19px;
  background: #f5f7fb; border: 1px solid #e2e7f0; color: #8a94a6; font-size: 12px;
}
.search b { color: #c0c7d3; font-weight: 400; margin-right: 8px; }
.city { position: absolute; left: 444px; top: 16px; height: 38px; line-height: 38px; color: #475569; font-size: 12px; }
.city b { color: #0f172a; }
.top-actions { position: absolute; right: 26px; top: 16px; width: 250px; height: 38px; color: #64748b; font-size: 12px; }
.top-actions span { white-space: nowrap; }
.top-actions .bell { position: absolute; right: 152px; top: 9px; font-size: 16px; color: #64748b; }
.top-actions .dot { position: absolute; right: 147px; top: 5px; width: 7px; height: 7px; border-radius: 50%; background: #ff5a3c; }
.topbar-title { position: absolute; left: 26px; top: 19px; font-size: 15px; font-weight: 700; }
.topbar-sub { position: absolute; left: 26px; top: 42px; color: #94a3b8; font-size: 11px; }
.h1 { position: absolute; left: 28px; top: 94px; font-size: 28px; font-weight: 800; letter-spacing: .5px; }
.sub { position: absolute; left: 28px; top: 138px; color: #7b8496; font-size: 12px; }
.sub b { color: #ff5a3c; }
.btn { display: inline-block; height: 40px; line-height: 40px; padding: 0 20px; border-radius: 10px; font-size: 12px; font-weight: 700; text-align: center; white-space: nowrap; }
.btn-primary { background: #ff5a3c; color: #fff; }
.btn-dark { background: #0f172a; color: #fff; }
.btn-ghost { background: #fff; color: #334155; border: 1px solid #dbe2ec; }
.btn-green { background: #16a34a; color: #fff; }
.btn-red-ghost { background: #fff; color: #dc2626; border: 1px solid #fecaca; }
.btn-sm { height: 30px; line-height: 30px; padding: 0 12px; border-radius: 8px; font-size: 11px; }
.card {
  position: absolute; background: #fff; border: 1px solid #e9edf4; border-radius: 16px;
  box-shadow: 0 6px 18px rgba(15, 23, 42, .05);
}
.card-head { font-size: 15px; font-weight: 800; }
.muted { color: #7b8496; }
.small { font-size: 11px; }
.badge {
  display: inline-block; height: 22px; line-height: 22px; padding: 0 9px;
  border-radius: 11px; font-size: 10px; font-weight: 700; white-space: nowrap;
}
.badge-green { background: #e9f8ef; color: #15803d; }
.badge-orange { background: #fff3e6; color: #c2410c; }
.badge-red { background: #feecec; color: #b91c1c; }
.badge-gray { background: #f1f5f9; color: #64748b; }
.badge-blue { background: #eaf1ff; color: #1d4ed8; }
.badge-purple { background: #f3e8ff; color: #6d28d9; }
.hero {
  position: absolute; left: 28px; top: 180px; width: 1164px; height: 190px;
  background: #16213a; border-radius: 20px; overflow: hidden;
  box-shadow: 0 16px 30px rgba(15, 23, 42, .14);
}
.hero .c1 { position: absolute; right: 120px; top: -90px; width: 300px; height: 300px; border-radius: 50%; background: #1d2b49; }
.hero .c2 { position: absolute; right: -40px; top: 90px; width: 190px; height: 190px; border-radius: 50%; background: #223253; }
.hero .eyebrow { position: absolute; left: 30px; top: 24px; color: #ff8d75; font-size: 10px; font-weight: 800; letter-spacing: 2px; }
.hero .title { position: absolute; left: 30px; top: 48px; width: 600px; color: #fff; font-size: 30px; line-height: 1.28; font-weight: 800; }
.hero .meta { position: absolute; left: 30px; top: 128px; color: #aebbd0; font-size: 12px; }
.hero .cta { position: absolute; left: 30px; top: 150px; height: 34px; line-height: 34px; padding: 0 16px; border-radius: 9px; background: #ff5a3c; color: #fff; font-size: 11px; font-weight: 700; }
.hero .datebox { position: absolute; right: 34px; top: 28px; width: 136px; height: 132px; border-radius: 16px; background: #ff5a3c; color: #fff; }
.hero .datebox .d { position: absolute; left: 0; top: 14px; width: 136px; text-align: center; font-size: 52px; line-height: 56px; font-weight: 800; }
.hero .datebox .m { position: absolute; left: 0; top: 74px; width: 136px; text-align: center; font-size: 11px; letter-spacing: 2px; }
.hero .datebox .w { position: absolute; left: 0; top: 96px; width: 136px; text-align: center; font-size: 10px; color: #ffd8cf; letter-spacing: 1px; }
.chips { position: absolute; left: 28px; top: 390px; height: 36px; }
.chip {
  display: inline-block; height: 34px; line-height: 32px; padding: 0 17px;
  border-radius: 17px; border: 1px solid #e2e7f0; background: #fff;
  color: #475569; font-size: 12px; margin-right: 10px;
}
.chip.active { background: #0f172a; color: #fff; border-color: #0f172a; font-weight: 700; }
.filter-select {
  display: inline-block; height: 34px; line-height: 32px; padding: 0 14px;
  border-radius: 10px; border: 1px solid #e2e7f0; background: #fff; color: #475569; font-size: 12px; margin-left: 8px;
}
.section-row { position: absolute; left: 28px; top: 440px; width: 1164px; }
.section-title { font-size: 17px; font-weight: 800; }
.section-more { position: absolute; right: 0; top: 2px; color: #ff5a3c; font-size: 11px; font-weight: 700; }
.event-card {
  position: absolute; width: 372px; height: 200px; background: #fff;
  border: 1px solid #e9edf4; border-radius: 16px; overflow: hidden;
  box-shadow: 0 5px 14px rgba(15, 23, 42, .05);
}
.poster { position: absolute; left: 0; top: 0; width: 372px; height: 96px; overflow: hidden; }
.poster .circle { position: absolute; right: -22px; top: -42px; width: 130px; height: 130px; border-radius: 50%; background: rgba(255,255,255,.12); }
.poster .date { position: absolute; left: 16px; top: 12px; color: #fff; font-size: 23px; font-weight: 800; letter-spacing: 1px; }
.poster .date span { font-size: 10px; font-weight: 400; letter-spacing: 1px; color: rgba(255,255,255,.78); margin-left: 4px; }
.poster .kind { position: absolute; left: 16px; top: 50px; color: rgba(255,255,255,.82); font-size: 10px; letter-spacing: 2px; }
.poster .status { position: absolute; right: 12px; top: 12px; background: rgba(255,255,255,.94); color: #0f766e; font-size: 10px; font-weight: 700; padding: 5px 9px; border-radius: 11px; }
.event-title { position: absolute; left: 16px; top: 110px; width: 338px; font-size: 15px; font-weight: 800; white-space: nowrap; overflow: hidden; }
.event-meta { position: absolute; left: 16px; top: 136px; width: 338px; color: #7b8496; font-size: 11px; }
.event-foot { position: absolute; left: 16px; top: 162px; color: #ff5a3c; font-size: 16px; font-weight: 800; }
.event-foot span { color: #94a3b8; font-size: 10px; font-weight: 400; }
.event-deadline { position: absolute; right: 14px; top: 166px; color: #94a3b8; font-size: 10px; }
"""

# ---------------------------------------------------------------------------
# Shared components
# ---------------------------------------------------------------------------

def sidebar(active, role="参与者", items=None, note=None):
    if items is None:
        items = [("发现活动", ""), ("我的报名", "1"), ("电子票", ""), ("消息通知", "")]
    menu = ""
    for label, count in items:
        cls = "item active" if label == active else "item"
        cnt = f'<span class="count">{count}</span>' if count else ""
        menu += f'<div class="{cls}"><span class="item-dot"></span>{label}{cnt}</div>'
    note_html = ""
    if note:
        note_html = f'<div class="sidebar-note"><b>{note[0]}</b>{note[1]}</div>'
    return f"""
    <div class="sidebar">
      <div class="brand"><div class="logo">拾</div><div class="brand-name">拾光<span>现场</span></div></div>
      <div class="role-pill"><i></i>{role}</div>
      <div class="menu">{menu}</div>
      {note_html}
      <div class="profile">
        <div class="avatar">体</div>
        <div class="pname">体验用户</div>
        <div class="prole">演示账号</div>
      </div>
    </div>"""

def topbar(search=True, title="", sub=""):
    if search:
        left = '<div class="search">搜索活动、艺人或场馆</div><div class="city">城市：<b>上海</b></div>'
    else:
        left = f'<div class="topbar-title">{title}</div><div class="topbar-sub">{sub}</div>'
    return f"""
    <div class="topbar">
      {left}
      <div class="top-actions">
        <span style="position:absolute;right:100px;top:0;line-height:38px;">帮助中心</span>
        <span style="position:absolute;right:44px;top:0;line-height:38px;">体验用户</span>
        <span style="position:absolute;right:0;top:2px;width:34px;height:34px;border-radius:50%;background:#eef2f7;text-align:center;line-height:34px;color:#0f172a;font-weight:700;">体</span>
      </div>
    </div>"""

def page(body, extra_css=""):
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><style>{CSS}{extra_css}</style></head>
<body><div class="app">{body}</div></body></html>"""

def header(title, sub, right=""):
    return f'<div class="h1">{title}</div><div class="sub">{sub}</div>{right}'

def event_card(x, y, date, month, title, meta, price, status, status_cls, color, kind, deadline):
    return f"""
    <div class="event-card" style="left:{x}px;top:{y}px;">
      <div class="poster" style="background:{color};">
        <div class="circle"></div>
        <div class="date">{date}<span>{month}</span></div>
        <div class="kind">{kind}</div>
        <div class="status">{status}</div>
      </div>
      <div class="event-title">{title}</div>
      <div class="event-meta">{meta}</div>
      <div class="event-foot">¥ {price} <span>起</span></div>
      <div class="event-deadline">{deadline}</div>
    </div>"""

# ---------------------------------------------------------------------------
# Screen 01 - event list
# ---------------------------------------------------------------------------

def screen_list():
    body = sidebar("发现活动", "参与者") + f"""
    <div class="main">
      {topbar()}
      {header("发现好活动", "上海 · 本周有 <b>28</b> 场活动正在报名，按你的偏好推荐")}
      <div class="hero">
        <div class="c1"></div><div class="c2"></div>
        <div class="eyebrow">WEEKEND FEATURED · 本周精选</div>
        <div class="title">城市漫游音乐节<br>在日落之前，听见城市</div>
        <div class="meta">10 月 31 日 14:00 · 徐汇滨江草坪 · 余票充足</div>
        <div class="cta">查看详情 →</div>
        <div class="datebox"><div class="d">31</div><div class="m">OCTOBER</div><div class="w">SATURDAY</div></div>
      </div>
      <div class="chips">
        <span class="chip active">全部</span><span class="chip">音乐节</span><span class="chip">戏剧</span>
        <span class="chip">展览</span><span class="chip">亲子</span><span class="chip">运动</span>
        <span class="filter-select">时间：本周 ▾</span><span class="filter-select">价格 ▾</span><span class="filter-select">区域 ▾</span>
      </div>
      <div class="section-row"><span class="section-title">为你推荐</span><span class="section-more">查看全部 28 场 →</span></div>
      {event_card(28, 470, "30", "OCT", "秋日爵士夜 · 三重奏", "10 月 30 日 19:30 · 蓝调小剧场", "180", "余票 42", "green", "#1d4ed8", "JAZZ NIGHT", "报名截止 10/30")}
      {event_card(424, 470, "31", "OCT", "沉浸式话剧《夜航》", "10 月 31 日 19:30 · 西岸艺术中心", "280", "余票 8", "orange", "#7c3aed", "THEATRE", "报名截止 10/30")}
      {event_card(820, 470, "01", "NOV", "草间弥生：无限镜屋", "11 月 1 日 10:00 · 当代艺术博物馆", "120", "已售罄", "gray", "#0f766e", "EXHIBITION", "可加入候补")}
      {event_card(28, 686, "02", "NOV", "亲子科学秀《飞向月球》", "11 月 2 日 14:00 · 科技馆剧场", "99", "余票 26", "green", "#b45309", "FAMILY", "报名截止 11/01")}
      {event_card(424, 686, "02", "NOV", "城市骑行 · 落日线", "11 月 2 日 16:00 · 徐汇滨江集合", "68", "余票 15", "green", "#be123c", "OUTDOOR", "报名截止 11/01")}
      {event_card(820, 686, "03", "NOV", "即兴喜剧开放麦", "11 月 3 日 20:00 · 喜剧盒子", "80", "已售罄", "purple", "#0e7490", "COMEDY", "候补 12 人")}
    </div>"""
    return page(body)

# ---------------------------------------------------------------------------
# Screen 02 - detail and booking
# ---------------------------------------------------------------------------

def screen_detail():
    body = sidebar("发现活动", "参与者") + f"""
    <div class="main">
      {topbar()}
      <div style="position:absolute;left:28px;top:92px;color:#64748b;font-size:11px;">← 返回活动列表</div>
      <div class="h1" style="top:118px;font-size:26px;">城市漫游音乐节</div>
      <div class="sub" style="top:158px;">10 月 31 日 14:00 · 徐汇滨江草坪 · 上海市徐汇区龙腾大道 2600 号</div>
      <div class="detail-cover" style="position:absolute;left:28px;top:192px;width:760px;height:238px;border-radius:18px;background:#16213a;overflow:hidden;">
        <div style="position:absolute;right:-40px;top:-70px;width:300px;height:300px;border-radius:50%;background:#223253;"></div>
        <div style="position:absolute;left:30px;top:26px;color:#ff8d75;font-size:10px;letter-spacing:2px;font-weight:800;">LIVE IN THE CITY</div>
        <div style="position:absolute;left:30px;top:58px;color:#fff;font-size:34px;line-height:1.25;font-weight:800;">在日落之前<br>听见城市</div>
        <div style="position:absolute;left:30px;top:186px;color:#aebbd0;font-size:11px;">3 组独立乐队 · 2 小时不间断 · 草坪开放</div>
        <div style="position:absolute;right:34px;top:34px;width:110px;height:110px;border-radius:16px;background:#ff5a3c;color:#fff;text-align:center;">
          <div style="font-size:38px;font-weight:800;line-height:50px;">31</div><div style="font-size:10px;letter-spacing:2px;">OCT / SAT</div>
        </div>
      </div>
      <div class="info-box" style="position:absolute;left:28px;top:448px;width:242px;height:72px;">
        <div class="info-k">演出时间</div><div class="info-v">10/31 14:00–17:00</div><div class="info-s">提前 30 分钟入场</div>
      </div>
      <div class="info-box" style="position:absolute;left:284px;top:448px;width:242px;height:72px;">
        <div class="info-k">场地</div><div class="info-v">徐汇滨江草坪</div><div class="info-s">龙腾大道 2600 号</div>
      </div>
      <div class="info-box" style="position:absolute;left:540px;top:448px;width:248px;height:72px;">
        <div class="info-k">主办方</div><div class="info-v">拾光文化</div><div class="info-s">已通过平台认证</div>
      </div>
      <div style="position:absolute;left:28px;top:546px;width:760px;">
        <div class="card-head" style="font-size:16px;">活动介绍</div>
        <div style="margin-top:10px;color:#64748b;font-size:12px;line-height:1.9;">城市漫游音乐节把舞台搬到江边草坪。三组独立乐队轮番上场，日落、江风与现场音乐一起发生。请自带野餐垫，场地内不设固定座位。</div>
      </div>
      <div style="position:absolute;left:28px;top:660px;width:760px;">
        <div class="card-head" style="font-size:16px;">演出阵容</div>
        <div class="lineup" style="left:0;top:24px;"><b>16:00</b> 落日飞车</div>
        <div class="lineup" style="left:254px;top:24px;"><b>17:30</b> 橘子海</div>
        <div class="lineup" style="left:508px;top:24px;"><b>19:00</b> 房东的猫</div>
      </div>
      <div class="card" style="left:820px;top:112px;width:372px;height:702px;">
        <div style="position:absolute;left:22px;top:20px;font-size:15px;font-weight:800;">选择票种</div>
        <div style="position:absolute;left:22px;top:46px;color:#7b8496;font-size:11px;">10/31 周六 14:00 · 场次 A</div>
        <div style="position:absolute;left:22px;top:70px;width:328px;height:1px;background:#edf1f6;"></div>
        <div style="position:absolute;left:22px;top:84px;color:#475569;font-size:11px;">场次</div>
        <div class="select-box" style="left:22px;top:103px;width:328px;">10 月 31 日 周六 14:00 <span style="float:right;color:#94a3b8;">▾</span></div>
        <div style="position:absolute;left:22px;top:160px;color:#475569;font-size:11px;">票种</div>
        <div style="position:absolute;left:246px;top:160px;color:#94a3b8;font-size:9px;">每账号每场次限 1 张</div>
        <div class="ticket-row selected" style="left:22px;top:178px;width:328px;">
          <div class="radio on"></div><div class="t-name">普通票</div><div class="t-desc">草坪区 · 含入场手环</div>
          <div class="t-price">¥180</div><div class="t-stock">余票 12</div>
        </div>
        <div class="ticket-row" style="left:22px;top:248px;width:328px;">
          <div class="radio"></div><div class="t-name">学生票</div><div class="t-desc">需现场核验学生证</div>
          <div class="t-price">¥120</div><div class="t-stock">余票 3</div>
        </div>
        <div class="ticket-row soldout" style="left:22px;top:318px;width:328px;">
          <div class="radio"></div><div class="t-name">VIP 通票</div><div class="t-desc">前排观演 · 含饮品</div>
          <div class="t-price">¥380</div><div class="t-stock">已售罄</div>
          <div class="waitlink">已售罄 · 加入候补 →</div>
        </div>
        


        <div style="position:absolute;left:22px;top:482px;width:328px;height:1px;background:#edf1f6;"></div>
        <div style="position:absolute;left:22px;top:420px;color:#7b8496;font-size:11px;">应付合计</div>
        <div style="position:absolute;left:22px;top:438px;color:#ff5a3c;font-size:28px;font-weight:800;">¥180</div>
        <div class="btn btn-primary" style="position:absolute;left:22px;top:486px;width:328px;">立即报名</div>
        <div style="position:absolute;left:22px;top:540px;width:328px;color:#7b8496;font-size:10px;line-height:1.7;">提交后为你保留名额 15 分钟，请在倒计时内确认。截止 10/30 18:00。无余票的票种可加入候补，按加入时间自动递补。</div>
        <div style="position:absolute;left:22px;top:594px;color:#0f766e;font-size:10px;">✓ 平台担保 · 活动取消自动全额退款</div>
      </div>
    </div>"""
    extra = """
    .detail-cover { }
    .info-box { position:absolute;background:#fff;border:1px solid #e9edf4;border-radius:12px;padding:14px 16px; }
    .info-k { color:#94a3b8;font-size:10px; }
    .info-v { color:#0f172a;font-size:13px;font-weight:700;margin-top:4px; }
    .info-s { color:#94a3b8;font-size:10px;margin-top:2px; }
    .lineup { position:absolute;width:220px;height:56px;background:#fff;border:1px solid #e9edf4;border-radius:10px;padding:12px 14px;color:#334155;font-size:12px; }
    .lineup b { display:block;color:#ff5a3c;font-size:11px;margin-bottom:3px; }
    .select-box { position:absolute;height:40px;line-height:38px;padding:0 13px;border:1px solid #dbe2ec;border-radius:9px;color:#334155;font-size:12px;background:#fff; }
    .ticket-row { position:absolute;height:58px;border:1px solid #e5eaf2;border-radius:10px;background:#fff; }
    .ticket-row.selected { border-color:#ff5a3c;background:#fff8f6; }
    .ticket-row.soldout { background:#f8fafc;color:#94a3b8; }
    .radio { position:absolute;left:12px;top:22px;width:12px;height:12px;border:1px solid #cbd5e1;border-radius:50%;background:#fff; }
    .radio.on { border:4px solid #ff5a3c; }
    .t-name { position:absolute;left:32px;top:10px;color:#0f172a;font-size:12px;font-weight:700; }
    .t-desc { position:absolute;left:32px;top:28px;color:#94a3b8;font-size:10px; }
    .t-price { position:absolute;right:14px;top:10px;color:#ff5a3c;font-size:13px;font-weight:800; }
    .t-stock { position:absolute;right:14px;top:31px;color:#16a34a;font-size:10px; }
    .soldout .t-price { color:#94a3b8; }
    .soldout .t-stock { display:none; }
    .waitlink { position:absolute;right:12px;top:31px;color:#ff5a3c;font-size:10px;font-weight:700; }
    .stepper { position:absolute;width:110px;height:34px;border:1px solid #dbe2ec;border-radius:8px; }
    .stepper span { position:absolute;top:0;width:32px;text-align:center;line-height:32px;color:#64748b;font-size:15px; }
    .stepper span:first-child { left:0; } .stepper span:last-child { right:0; }
    .stepper b { position:absolute;left:38px;top:0;width:34px;text-align:center;line-height:32px;font-size:12px; }
    """
    return page(body, extra)

# ---------------------------------------------------------------------------
# Screen 03 - pending confirmation countdown
# ---------------------------------------------------------------------------

def screen_countdown():
    body = f"""
    <div style="position:absolute;left:0;top:0;width:1440px;height:900px;background:#0f172a;"></div>
    <div style="position:absolute;left:-90px;top:-140px;width:420px;height:420px;border-radius:50%;background:#17233b;"></div>
    <div style="position:absolute;right:-80px;bottom:-160px;width:460px;height:460px;border-radius:50%;background:#18243c;"></div>
    <div class="brand" style="left:36px;top:30px;"><div class="logo">拾</div><div class="brand-name" style="color:#fff;">拾光<span>现场</span></div></div>
    <div style="position:absolute;right:38px;top:30px;height:36px;line-height:36px;color:#94a3b8;font-size:12px;">← 返回活动详情</div>
    <div class="card" style="left:340px;top:190px;width:760px;height:520px;border-radius:22px;">
      <div style="position:absolute;right:28px;top:26px;color:#94a3b8;font-size:10px;">订单号 REG-20261031-0286</div>
      <div style="position:absolute;left:30px;top:28px;width:34px;height:34px;border-radius:50%;background:#e9f8ef;color:#16a34a;text-align:center;line-height:34px;font-size:16px;font-weight:800;">✓</div>
      <div style="position:absolute;left:76px;top:25px;font-size:20px;font-weight:800;">报名已提交</div>
      <div style="position:absolute;left:76px;top:54px;color:#7b8496;font-size:11px;">名额已为你保留，请在倒计时结束前确认</div>
      <div style="position:absolute;left:30px;top:92px;width:700px;height:70px;background:#f7f9fc;border-radius:12px;">
        <div style="position:absolute;left:16px;top:13px;color:#94a3b8;font-size:10px;">活动</div>
        <div style="position:absolute;left:16px;top:32px;color:#0f172a;font-size:13px;font-weight:700;">城市漫游音乐节</div>
        <div style="position:absolute;left:246px;top:13px;color:#94a3b8;font-size:10px;">场次</div>
        <div style="position:absolute;left:246px;top:32px;color:#0f172a;font-size:13px;font-weight:700;">10/31 周六 14:00</div>
        <div style="position:absolute;left:472px;top:13px;color:#94a3b8;font-size:10px;">票种</div>
        <div style="position:absolute;left:472px;top:32px;color:#0f172a;font-size:13px;font-weight:700;">普通票</div>
      </div>
      <div style="position:absolute;left:30px;top:190px;color:#7b8496;font-size:12px;">请在倒计时结束前确认报名</div>
      <div style="position:absolute;left:28px;top:212px;color:#ff5a3c;font-size:70px;line-height:78px;font-weight:800;letter-spacing:3px;">14:59</div>
      <div style="position:absolute;left:30px;top:304px;width:700px;height:8px;background:#f1f5f9;border-radius:4px;">
        <div style="width:82%;height:8px;background:#ff5a3c;border-radius:4px;"></div>
      </div>
      <div style="position:absolute;left:30px;top:322px;color:#94a3b8;font-size:10px;">剩余 14 分 59 秒 · 超时未确认将自动释放名额</div>
      <div class="btn btn-primary" style="position:absolute;left:30px;top:376px;width:330px;height:46px;line-height:46px;font-size:13px;">确认报名</div>
      <div class="btn btn-ghost" style="position:absolute;left:380px;top:376px;width:350px;height:46px;line-height:46px;font-size:13px;">取消报名</div>
      <div style="position:absolute;left:30px;top:444px;width:700px;height:1px;background:#edf1f6;"></div>
      <div style="position:absolute;left:30px;top:462px;color:#94a3b8;font-size:10px;line-height:1.8;">确认后将生成电子票，可在“我的报名”中查看。</div>
      <div style="position:absolute;right:30px;top:462px;color:#0f766e;font-size:10px;">✓ 名额已锁定</div>
    </div>
    """
    return page(body)

def qr_html(seed=3):
    n = 21
    rows = []
    for y in range(n):
        cells = []
        for x in range(n):
            dark = ((x * 7 + y * 13 + seed * 17) % 5 < 2)
            for ox, oy in ((0, 0), (14, 0), (0, 14)):
                if ox <= x < ox + 7 and oy <= y < oy + 7:
                    dx, dy = x - ox, y - oy
                    dark = (dx in (0, 6) or dy in (0, 6) or (2 <= dx <= 4 and 2 <= dy <= 4))
            cells.append('<td style="width:6px;height:6px;padding:0;background:%s;"></td>' % ('#0f172a' if dark else '#ffffff'))
        rows.append('<tr>' + ''.join(cells) + '</tr>')
    return '<table class="qr" style="border-collapse:collapse;table-layout:fixed;width:126px;height:126px;">' + ''.join(rows) + '</table>'


def screen_my_registrations():
    body = sidebar("我的报名", "参与者", [("发现活动", ""), ("我的报名", "1"), ("电子票", ""), ("消息通知", "")]) + f"""
    <div class="main">
      {topbar()}
      {header("我的报名", "共 4 条报名记录，其中 1 条待确认")}
      <div class="tabs" style="left:28px;top:178px;">
        <span class="tab active">全部 <b>4</b></span><span class="tab">待确认 <b>1</b></span>
        <span class="tab">已确认 <b>2</b></span><span class="tab">已结束 <b>1</b></span>
      </div>
      <div class="reg-card selected" style="left:28px;top:232px;width:720px;">
        <div class="reg-date" style="background:#1d4ed8;">30<span>OCT</span></div>
        <div class="reg-title">秋日爵士夜 · 三重奏</div>
        <div class="reg-meta">10/30 周五 19:30 · 学生票 × 1 · 场次 A</div>
        <div class="badge badge-green" style="position:absolute;right:18px;top:18px;">已确认</div>
        <div class="reg-order">订单 REG-20261030-0142</div>
        <div class="reg-action">查看电子票 →</div>
      </div>
      <div class="reg-card" style="left:28px;top:376px;width:720px;">
        <div class="reg-date" style="background:#ff5a3c;">31<span>OCT</span></div>
        <div class="reg-title">城市漫游音乐节</div>
        <div class="reg-meta">10/31 周六 14:00 · 普通票 × 1 · 场次 A</div>
        <div class="badge badge-orange" style="position:absolute;right:18px;top:18px;">待确认</div>
        <div class="reg-order">订单 REG-20261031-0286</div>
        <div class="reg-action">去确认 →</div>
      </div>
      <div class="reg-card" style="left:28px;top:520px;width:720px;">
        <div class="reg-date" style="background:#0f766e;">02<span>NOV</span></div>
        <div class="reg-title">亲子科学秀《飞向月球》</div>
        <div class="reg-meta">11/02 周日 14:00 · 普通票 × 1 · 场次 A</div>
        <div class="badge badge-blue" style="position:absolute;right:18px;top:18px;">已核验</div>
        <div class="reg-order">订单 REG-20261102-0068</div>
        <div class="reg-action">查看详情 →</div>
      </div>
      <div class="reg-card" style="left:28px;top:664px;width:720px;">
        <div class="reg-date" style="background:#64748b;">01<span>NOV</span></div>
        <div class="reg-title">草间弥生：无限镜屋</div>
        <div class="reg-meta">11/01 周日 10:00 · 普通票 × 1 · 场次 B</div>
        <div class="badge badge-gray" style="position:absolute;right:18px;top:18px;">已取消</div>
        <div class="reg-order">订单 REG-20261101-0031</div>
        <div class="reg-action">查看详情 →</div>
      </div>
      <div class="card" style="left:780px;top:180px;width:412px;height:650px;overflow:hidden;">
        <div style="position:absolute;left:0;top:0;width:412px;height:96px;background:#16213a;">
          <div style="position:absolute;left:22px;top:18px;color:#ff8d75;font-size:9px;letter-spacing:2px;font-weight:700;">E-TICKET · 电子票</div>
          <div style="position:absolute;left:22px;top:38px;width:330px;color:#fff;font-size:18px;font-weight:800;">秋日爵士夜 · 三重奏</div>
          <div style="position:absolute;left:22px;top:66px;color:#aebbd0;font-size:10px;">10/30 周五 19:30 · 蓝调小剧场</div>
          <div class="badge badge-green" style="position:absolute;right:18px;top:18px;">已确认</div>
        </div>
        <div style="position:absolute;left:24px;top:118px;color:#94a3b8;font-size:10px;">入场二维码</div>
        <div style="position:absolute;left:131px;top:140px;width:150px;height:150px;background:#fff;border:1px solid #e9edf4;padding:12px;">{qr_html(6)}</div>
        <div style="position:absolute;left:22px;top:306px;width:368px;text-align:center;color:#0f172a;font-size:13px;font-weight:700;letter-spacing:1px;">T2026103000142</div>
        <div style="position:absolute;left:22px;top:330px;width:368px;text-align:center;color:#94a3b8;font-size:10px;">请在检票时间窗内出示，截图无效</div>
        <div style="position:absolute;left:22px;top:364px;width:368px;height:1px;background:#edf1f6;"></div>
        <div style="position:absolute;left:24px;top:384px;color:#94a3b8;font-size:10px;">持票人</div>
        <div style="position:absolute;left:24px;top:402px;color:#0f172a;font-size:12px;font-weight:700;">体验用户 · U1001</div>
        <div style="position:absolute;left:216px;top:384px;color:#94a3b8;font-size:10px;">票种</div>
        <div style="position:absolute;left:216px;top:402px;color:#0f172a;font-size:12px;font-weight:700;">学生票 × 1</div>
        <div style="position:absolute;left:24px;top:438px;color:#94a3b8;font-size:10px;">场次</div>
        <div style="position:absolute;left:24px;top:456px;color:#0f172a;font-size:12px;font-weight:700;">10/30 周五 19:30 · 场次 A</div>
        <div style="position:absolute;left:216px;top:438px;color:#94a3b8;font-size:10px;">座位</div>
        <div style="position:absolute;left:216px;top:456px;color:#0f172a;font-size:12px;font-weight:700;">A 区 · 对号入座</div>
        <div style="position:absolute;left:22px;top:500px;width:368px;height:1px;border-top:1px dashed #dbe2ec;"></div>
        <div style="position:absolute;left:24px;top:518px;color:#94a3b8;font-size:10px;line-height:1.8;">入场须知：一票一人，仅限本人使用；<br>重复核验不重复入场；活动取消自动退款。</div>
        <div class="btn btn-primary" style="position:absolute;left:22px;top:582px;width:368px;">出示二维码验票</div>
      </div>
    </div>"""
    extra = """
    .tabs { position:absolute;height:34px; }
    .tab { display:inline-block;height:32px;line-height:30px;padding:0 15px;margin-right:8px;border-radius:16px;border:1px solid #e2e7f0;background:#fff;color:#64748b;font-size:11px; }
    .tab.active { background:#0f172a;border-color:#0f172a;color:#fff;font-weight:700; }
    .tab b { color:#ff5a3c;font-weight:700;margin-left:3px; }
    .reg-card { position:absolute;height:130px;background:#fff;border:1px solid #e9edf4;border-radius:14px; }
    .reg-card.selected { border-color:#ff5a3c;box-shadow:0 6px 18px rgba(255,90,60,.1); }
    .reg-date { position:absolute;left:16px;top:18px;width:58px;height:58px;border-radius:12px;color:#fff;text-align:center;font-size:21px;font-weight:800;line-height:32px; }
    .reg-date span { display:block;font-size:9px;font-weight:400;letter-spacing:1px;line-height:12px;color:rgba(255,255,255,.82); }
    .reg-title { position:absolute;left:90px;top:20px;font-size:14px;font-weight:800; }
    .reg-meta { position:absolute;left:90px;top:46px;color:#7b8496;font-size:11px; }
    .reg-order { position:absolute;left:90px;top:70px;color:#a0a9b8;font-size:10px; }
    .reg-action { position:absolute;right:18px;bottom:18px;color:#ff5a3c;font-size:11px;font-weight:700; }
    """
    return page(body, extra)


def screen_organizer():
    body = sidebar("活动管理", "组织者", [("工作台", ""), ("活动管理", ""), ("报名名单", ""), ("数据统计", ""), ("操作日志", "")], None) + f"""
    <div class="main">
      {topbar(False, "组织者中心", "活动运营 · 拾光文化")}
      {header("活动管理", "管理活动、场次与票种，提交审核后由平台发布", '<div class="btn btn-primary" style="position:absolute;right:28px;top:94px;">+ 创建活动</div>')}
      <div class="kpi" style="left:28px;top:180px;"><div class="k">进行中活动</div><div class="v">3</div></div>
      <div class="kpi" style="left:320px;top:180px;"><div class="k">待审核</div><div class="v" style="color:#d97706;">1</div></div>
      <div class="kpi" style="left:612px;top:180px;"><div class="k">本月报名</div><div class="v">1,284</div></div>
      <div class="kpi" style="left:904px;top:180px;"><div class="k">平均到场率</div><div class="v">86.4%</div></div>
      <div class="filter-bar" style="left:28px;top:300px;width:1164px;">
        <span class="fake-input" style="left:14px;width:280px;">搜索活动名称</span>
        <span class="fake-select" style="left:310px;width:130px;">全部状态 ▾</span>
        <span class="fake-select" style="left:452px;width:150px;">近 30 天 ▾</span>
        <span style="position:absolute;left:624px;top:14px;color:#94a3b8;font-size:10px;">共 5 个活动</span>
        <span class="btn btn-ghost btn-sm" style="position:absolute;right:12px;top:11px;">导出列表</span>
      </div>
      <div class="table-wrap" style="left:28px;top:350px;width:1164px;">
        <table class="table">
          <tr><th style="width:310px;">活动</th><th style="width:220px;">场次 / 票种</th><th style="width:170px;">报名 / 名额</th><th style="width:120px;">状态</th><th style="width:150px;">更新时间</th><th style="width:194px;">操作</th></tr>
          <tr><td><div class="strong">城市漫游音乐节</div><div class="small">徐汇滨江草坪 · 3 个场次</div></td><td>10/31 场次 A<br><span class="small">普通 / 学生 / VIP</span></td><td><b>986</b> / 1,200<div class="mini-bar"><i style="width:82%"></i></div></td><td><span class="badge badge-green">已发布</span></td><td class="small">10-29 18:20</td><td><span class="link">查看</span><span class="link">编辑</span><span class="link red">取消</span></td></tr>
          <tr><td><div class="strong">秋日爵士夜 · 三重奏</div><div class="small">蓝调小剧场 · 2 个场次</div></td><td>10/30 场次 A<br><span class="small">普通 / 学生</span></td><td><b>42</b> / 80<div class="mini-bar"><i style="width:53%"></i></div></td><td><span class="badge badge-orange">待审核</span></td><td class="small">10-29 17:40</td><td><span class="link">查看</span><span class="link">撤回</span></td></tr>
          <tr><td><div class="strong">沉浸式话剧《夜航》</div><div class="small" style="color:#dc2626;">驳回理由：缺少场地证明</div></td><td>11/01 场次 A<br><span class="small">普通 / VIP</span></td><td><b>0</b> / 120<div class="mini-bar"><i style="width:0%"></i></div></td><td><span class="badge badge-red">已驳回</span></td><td class="small">10-29 16:12</td><td><span class="link">修改</span><span class="link">重新提交</span></td></tr>
          <tr><td><div class="strong">亲子科学秀《飞向月球》</div><div class="small">科技馆剧场 · 1 个场次</div></td><td>11/02 场次 A<br><span class="small">普通 / 亲子套票</span></td><td><b>0</b> / 300<div class="mini-bar"><i style="width:0%"></i></div></td><td><span class="badge badge-gray">草稿</span></td><td class="small">10-28 20:05</td><td><span class="link">编辑</span><span class="link">提交审核</span></td></tr>
          <tr><td><div class="strong">城市骑行 · 落日线</div><div class="small">徐汇滨江集合 · 1 个场次</div></td><td>11/02 场次 A<br><span class="small">普通票</span></td><td><b>30</b> / 30<div class="mini-bar"><i style="width:100%"></i></div></td><td><span class="badge badge-blue">已结束</span></td><td class="small">10-27 10:00</td><td><span class="link">查看</span><span class="link">统计</span></td></tr>
        </table>
        <div class="table-foot"><span>共 5 条记录</span><span class="pager">上一页　<b>1</b>　2　3　下一页</span></div>
      </div>
    </div>"""
    extra = """
    .kpi { position:absolute;width:276px;height:96px;background:#fff;border:1px solid #e9edf4;border-radius:14px;padding:16px 18px; }
    .kpi .k { color:#94a3b8;font-size:10px; }
    .kpi .v { color:#0f172a;font-size:25px;font-weight:800;margin-top:7px; }
    .kpi .t { color:#16a34a;font-size:10px;margin-top:2px; }
    .filter-bar { position:absolute;height:52px;background:#fff;border:1px solid #e9edf4;border-radius:12px; }
    .fake-input { position:absolute;top:12px;height:28px;line-height:28px;padding-left:12px;background:#f7f9fc;border:1px solid #e2e7f0;border-radius:7px;color:#a0a9b8;font-size:10px; }
    .fake-select { position:absolute;top:12px;height:28px;line-height:26px;padding-left:10px;border:1px solid #e2e7f0;border-radius:7px;color:#64748b;font-size:10px; }
    .table-wrap { position:absolute;background:#fff;border:1px solid #e9edf4;border-radius:14px;overflow:hidden; }
    .table { width:100%;border-collapse:collapse;table-layout:fixed; }
    .table th { height:42px;background:#f8fafc;color:#64748b;font-size:10px;font-weight:400;text-align:left;padding:0 12px;border-bottom:1px solid #edf1f6; }
    .table td { height:74px;padding:0 12px;border-bottom:1px solid #f1f5f9;vertical-align:middle;color:#334155;font-size:11px; }
    .table tr:last-child td { border-bottom:none; }
    .strong { color:#0f172a;font-size:12px;font-weight:700; }
    .small { color:#94a3b8;font-size:10px; }
    .link { color:#2563eb;font-size:10px;margin-right:9px; }
    .link.red { color:#dc2626; }
    .mini-bar { width:100px;height:4px;background:#edf1f6;border-radius:2px;margin-top:5px; }
    .mini-bar i { display:block;height:4px;background:#ff5a3c;border-radius:2px; }
    .table-foot { height:40px;line-height:40px;padding:0 14px;color:#94a3b8;font-size:10px;border-top:1px solid #edf1f6; }
    .pager { float:right;color:#64748b; }
    .pager b { color:#ff5a3c; }
    """
    return page(body, extra)


def screen_admin():
    body = sidebar("活动审核", "平台管理员", [("审核队列", "3"), ("活动管理", ""), ("用户权限", ""), ("操作日志", ""), ("数据统计", "")], None) + f"""
    <div class="main">
      {topbar(False, "平台管理后台", "审核与治理 · 活动票务")}
      {header("活动审核", "3 个活动等待审核，请核对场地、票种与材料", '<div class="badge badge-orange" style="position:absolute;right:28px;top:102px;height:30px;line-height:30px;font-size:11px;">待审核 3</div>')}
      <div class="card" style="left:28px;top:180px;width:360px;height:660px;">
        <div style="position:absolute;left:18px;top:18px;font-size:14px;font-weight:800;">待审核队列</div>
        <div style="position:absolute;left:18px;top:44px;color:#94a3b8;font-size:10px;">按提交时间排序</div>
        <div class="queue-item selected" style="left:14px;top:76px;"><div class="q-title">城市漫游音乐节</div><div class="q-meta">拾光文化 · 10-29 18:20</div><div class="badge badge-orange" style="position:absolute;right:12px;top:12px;">待审核</div></div>
        <div class="queue-item" style="left:14px;top:176px;"><div class="q-title">秋日爵士夜 · 三重奏</div><div class="q-meta">蓝调文化 · 10-29 17:40</div></div>
        <div class="queue-item" style="left:14px;top:276px;"><div class="q-title">沉浸式话剧《夜航》</div><div class="q-meta">西岸剧社 · 10-29 16:12</div></div>
        <div style="position:absolute;left:18px;top:390px;width:324px;height:1px;background:#edf1f6;"></div>

      </div>
      <div class="card" style="left:412px;top:180px;width:780px;height:660px;">
        <div style="position:absolute;left:24px;top:22px;font-size:18px;font-weight:800;">城市漫游音乐节</div>
        <div class="badge badge-orange" style="position:absolute;left:24px;top:54px;">待审核</div>
        <div style="position:absolute;left:112px;top:58px;color:#94a3b8;font-size:10px;">活动编号 EV-20261031-01 · 提交于 10-29 18:20</div>
        <div style="position:absolute;left:24px;top:96px;width:732px;height:1px;background:#edf1f6;"></div>
        <div class="kv" style="left:24px;top:112px;"><div class="k">主办方</div><div class="v">拾光文化 · 已认证</div></div>
        <div class="kv" style="left:268px;top:112px;"><div class="k">活动类型</div><div class="v">音乐节 · 户外</div></div>
        <div class="kv" style="left:512px;top:112px;"><div class="k">预计人数</div><div class="v">1,200 人</div></div>
        <div class="kv" style="left:24px;top:176px;"><div class="k">场地</div><div class="v">徐汇滨江草坪</div></div>
        <div class="kv" style="left:268px;top:176px;"><div class="k">场次</div><div class="v">10/31 14:00–17:00</div></div>
        <div class="kv" style="left:512px;top:176px;"><div class="k">报名截止</div><div class="v">10/30 18:00</div></div>
        <div style="position:absolute;left:24px;top:236px;font-size:12px;font-weight:700;">票种与名额</div>
        <table class="mini-table" style="left:24px;top:258px;width:732px;">
          <tr><th style="width:220px;">票种</th><th style="width:160px;">价格</th><th style="width:160px;">名额</th><th>说明</th></tr>
          <tr><td>普通票</td><td>¥180</td><td>800</td><td>草坪区</td></tr>
          <tr><td>学生票</td><td>¥120</td><td>300</td><td>需学生证</td></tr>
          <tr><td>VIP 通票</td><td>¥380</td><td>100</td><td>前排 + 饮品</td></tr>
        </table>
        <div style="position:absolute;left:24px;top:414px;font-size:12px;font-weight:700;">审核材料</div>
        <div class="file-box" style="left:24px;top:436px;"><b>场地证明.pdf</b><span>2.4 MB · 已上传</span></div>
        <div class="file-box" style="left:264px;top:436px;"><b>安全预案.pdf</b><span>1.1 MB · 已上传</span></div>
        <div style="position:absolute;left:24px;top:494px;width:732px;height:1px;background:#edf1f6;"></div>
        <div style="position:absolute;left:24px;top:510px;font-size:11px;font-weight:700;">审核意见 <span style="color:#dc2626;">*</span></div>
        <div style="position:absolute;left:24px;top:530px;width:732px;height:58px;border:1px solid #e2e7f0;border-radius:8px;padding:10px 12px;color:#a0a9b8;font-size:10px;">驳回时必须填写理由，例如：缺少场地证明 / 票种名额与场地容量不符</div>
        <div style="position:absolute;left:24px;top:592px;color:#94a3b8;font-size:10px;">通过后立即发布；驳回后组织者可修改并重新提交。</div>
        <div class="btn btn-red-ghost" style="position:absolute;left:24px;top:610px;width:120px;">驳回</div>
        <div class="btn btn-green" style="position:absolute;left:156px;top:610px;width:160px;">通过并发布</div>
        <div style="position:absolute;right:24px;top:618px;color:#94a3b8;font-size:10px;">审核人：平台管理员</div>
      </div>
    </div>"""
    extra = """
    .queue-item { position:absolute;width:332px;height:86px;background:#fff;border:1px solid #edf1f6;border-radius:10px; }
    .queue-item.selected { background:#fff8f6;border-color:#ff5a3c; }
    .q-title { position:absolute;left:12px;top:14px;font-size:12px;font-weight:700; }
    .q-meta { position:absolute;left:12px;top:38px;color:#94a3b8;font-size:10px; }
    .kv .k { color:#94a3b8;font-size:10px; }
    .kv .v { color:#0f172a;font-size:12px;font-weight:700;margin-top:3px; }
    .kv { position:absolute;width:220px; }
    .mini-table { position:absolute;border-collapse:collapse;table-layout:fixed; }
    .mini-table th { height:32px;background:#f8fafc;color:#64748b;font-size:10px;font-weight:400;text-align:left;padding:0 10px;border-bottom:1px solid #edf1f6; }
    .mini-table td { height:34px;padding:0 10px;border-bottom:1px solid #f5f7fa;color:#334155;font-size:11px; }
    .file-box { position:absolute;width:220px;height:44px;background:#f8fafc;border:1px solid #edf1f6;border-radius:8px;padding:8px 10px; }
    .file-box b { display:block;color:#334155;font-size:10px; }
    .file-box span { color:#94a3b8;font-size:9px; }
    """
    return page(body, extra)


def screen_inspector():
    body = sidebar("扫码验票", "检票人员", [("扫码验票", ""), ("手工输入", ""), ("核验记录", "")], ("授权场次", "城市漫游音乐节 · 10/31 场次 A\n检票窗 18:30–21:00")) + f"""
    <div class="main">
      {topbar(False, "检票工作台", "城市漫游音乐节 · 10/31 场次 A")}
      <div style="position:absolute;right:28px;top:18px;height:30px;line-height:30px;padding:0 12px;border-radius:15px;background:#e9f8ef;color:#15803d;font-size:10px;font-weight:700;">● 检票时间窗内 · 18:30–21:00</div>
      {header("现场验票", "核对参与者、场次与票种后执行核验")}
      <div style="position:absolute;right:28px;top:108px;text-align:right;"><span style="color:#94a3b8;font-size:10px;">本场已核验</span><b style="color:#16a34a;font-size:22px;margin-left:8px;">326</b><span style="color:#94a3b8;font-size:10px;margin-left:16px;">重复核验</span><b style="color:#dc2626;font-size:22px;margin-left:8px;">4</b></div>
      <div class="card" style="left:28px;top:180px;width:520px;height:620px;">
        <div style="position:absolute;left:22px;top:18px;font-size:13px;font-weight:800;">扫描二维码</div>
        <div style="position:absolute;left:22px;top:42px;color:#94a3b8;font-size:10px;">将电子票二维码放入框内，自动识别</div>
        <div class="scan-box" style="left:96px;top:76px;">
          <div class="corner tl"></div><div class="corner tr"></div><div class="corner bl"></div><div class="corner br"></div>
          <div style="position:absolute;left:101px;top:77px;opacity:.15;">{qr_html(4)}</div>
          <div class="scan-line"></div>
          <div class="scan-hint">二维码 / 条形码</div>
        </div>
        <div style="position:absolute;left:22px;top:386px;width:476px;height:1px;background:#edf1f6;"></div>
        <div style="position:absolute;left:22px;top:402px;font-size:11px;font-weight:700;">或手工输入票号</div>
        <div style="position:absolute;left:22px;top:424px;width:320px;height:38px;line-height:38px;padding-left:12px;border:1px solid #dbe2ec;border-radius:8px;color:#a0a9b8;font-size:10px;">例如 T2026103100286</div>
        <div class="btn btn-primary" style="position:absolute;left:354px;top:424px;width:144px;height:38px;line-height:38px;">查询并核验</div>
        <div style="position:absolute;left:22px;top:482px;color:#94a3b8;font-size:10px;line-height:1.8;">仅可核验授权场次、检票时间窗内的已确认电子票。<br>待确认、已取消、已过期票券不得核验。</div>

      </div>
      <div class="card" style="left:580px;top:180px;width:612px;height:300px;overflow:hidden;">
        <div style="position:absolute;left:0;top:0;width:612px;height:6px;background:#16a34a;"></div>
        <div style="position:absolute;left:22px;top:24px;width:34px;height:34px;border-radius:50%;background:#e9f8ef;color:#16a34a;text-align:center;line-height:34px;font-size:18px;font-weight:800;">✓</div>
        <div style="position:absolute;left:68px;top:22px;font-size:18px;font-weight:800;color:#15803d;">核验成功</div>
        <div style="position:absolute;left:68px;top:50px;color:#94a3b8;font-size:10px;">该票有效，已记录到场</div>
        <div class="badge badge-green" style="position:absolute;right:22px;top:24px;">已核验</div>
        <div style="position:absolute;left:22px;top:84px;width:568px;height:1px;background:#edf1f6;"></div>
        <div class="kv2" style="left:22px;top:104px;"><div class="k">参与者</div><div class="v">体验用户</div></div>
        <div class="kv2" style="left:216px;top:104px;"><div class="k">票种</div><div class="v">普通票 × 1</div></div>
        <div class="kv2" style="left:410px;top:104px;"><div class="k">座位</div><div class="v">草坪区 · 自由站立</div></div>
        <div class="kv2" style="left:22px;top:164px;"><div class="k">票号</div><div class="v">T2026103100286</div></div>
        <div class="kv2" style="left:216px;top:164px;"><div class="k">场次</div><div class="v">10/31 周六 14:00</div></div>
        <div class="kv2" style="left:410px;top:164px;"><div class="k">核验时间</div><div class="v">19:18:32</div></div>
        <div style="position:absolute;left:22px;top:226px;width:568px;height:44px;background:#f0fdf4;border-radius:8px;padding:9px 12px;color:#15803d;font-size:10px;">已同步到场统计：本场 326 人；核验通道：1 号通道 · 检票员 李敏</div>
      </div>
      <div class="card" style="left:580px;top:500px;width:612px;height:300px;">
        <div style="position:absolute;left:22px;top:18px;font-size:13px;font-weight:800;">最近核验</div>
        <div style="position:absolute;right:22px;top:20px;color:#94a3b8;font-size:10px;">仅显示本场次</div>
        <div class="recent-row" style="left:16px;top:52px;"><span class="time">19:18</span><span class="name">体验用户</span><span class="ticket">T2026103100286</span><span class="ok">成功</span></div>
        <div class="recent-row" style="left:16px;top:104px;"><span class="time">19:16</span><span class="name">林书言</span><span class="ticket">T2026103100312</span><span class="ok">成功</span></div>
        <div class="recent-row dup" style="left:16px;top:156px;"><span class="time">19:12</span><span class="name">周予安</span><span class="ticket">T2026103100088</span><span class="dup-tag">重复核验</span></div>

      </div>
    </div>"""
    extra = """
    .scan-box { position:absolute;width:328px;height:280px;border:1px solid #e2e7f0;border-radius:14px;background:#f8fafc; }
    .corner { position:absolute;width:26px;height:26px;border-color:#ff5a3c;border-style:solid; }
    .corner.tl { left:14px;top:14px;border-width:3px 0 0 3px;border-radius:6px 0 0 0; }
    .corner.tr { right:14px;top:14px;border-width:3px 3px 0 0;border-radius:0 6px 0 0; }
    .corner.bl { left:14px;bottom:14px;border-width:0 0 3px 3px;border-radius:0 0 0 6px; }
    .corner.br { right:14px;bottom:14px;border-width:0 3px 3px 0;border-radius:0 0 6px 0; }
    .scan-line { position:absolute;left:26px;top:136px;width:276px;height:2px;background:#ff5a3c; }
    .scan-hint { position:absolute;left:0;top:126px;width:328px;text-align:center;color:#94a3b8;font-size:10px;background:#f8fafc;padding:4px 0; }
    .kv2 .k { color:#94a3b8;font-size:10px; }
    .kv2 .v { color:#0f172a;font-size:12px;font-weight:700;margin-top:3px; }
    .kv2 { position:absolute;width:180px; }
    .recent-row { position:absolute;width:580px;height:42px;background:#f8fafc;border-radius:8px; }
    .recent-row .time { position:absolute;left:12px;top:14px;color:#94a3b8;font-size:10px; }
    .recent-row .name { position:absolute;left:64px;top:13px;color:#0f172a;font-size:11px;font-weight:700; }
    .recent-row .ticket { position:absolute;left:196px;top:14px;color:#64748b;font-size:10px; }
    .recent-row .ok { position:absolute;right:12px;top:13px;color:#16a34a;font-size:10px;font-weight:700; }
    .recent-row.dup { background:#fff1f2;border:1px solid #fecdd3; }
    .recent-row .dup-tag { position:absolute;right:12px;top:12px;color:#dc2626;font-size:10px;font-weight:700; }
    """
    return page(body, extra)


def screen_stats():
    body = sidebar("数据统计", "组织者", [("工作台", ""), ("活动管理", ""), ("报名名单", ""), ("数据统计", ""), ("操作日志", "")], None) + f"""
    <div class="main">
      {topbar(False, "组织者中心", "活动运营 · 拾光文化")}
      {header("名单与统计", "城市漫游音乐节 · 10/31 场次 A · 数据截至 20:45", '<div class="btn btn-ghost" style="position:absolute;right:28px;top:94px;">↓ 导出名单</div>')}
      <div class="filter-bar" style="left:28px;top:168px;width:1164px;">
        <span class="fake-select" style="left:14px;width:280px;">城市漫游音乐节 ▾</span><span class="fake-select" style="left:306px;width:150px;">10/31 场次 A ▾</span><span class="fake-select" style="left:468px;width:130px;">全部票种 ▾</span><span style="position:absolute;left:620px;top:14px;color:#94a3b8;font-size:10px;">导出将记录操作人、时间、条件与条数</span><span class="btn btn-ghost btn-sm" style="position:absolute;right:12px;top:11px;">刷新</span>
      </div>
      <div class="kpi" style="left:28px;top:236px;"><div class="k">总名额</div><div class="v">1,200</div></div>
      <div class="kpi" style="left:212px;top:236px;"><div class="k">已确认</div><div class="v">986</div></div>
      <div class="kpi" style="left:396px;top:236px;"><div class="k">候补中</div><div class="v">34</div></div>
      <div class="kpi" style="left:580px;top:236px;"><div class="k">已核验</div><div class="v">842</div></div>
      <div class="kpi" style="left:764px;top:236px;"><div class="k">未到场</div><div class="v">144</div><div class="t" style="color:#dc2626;">检票窗结束后标记</div></div>
      <div class="kpi" style="left:948px;top:236px;"><div class="k">到场率</div><div class="v">85.4%</div><div class="t">842 / 986</div></div>
      <div class="card" style="left:28px;top:356px;width:720px;height:230px;">
        <div style="position:absolute;left:20px;top:18px;font-size:13px;font-weight:800;">各票种报名与核验</div>
        <div style="position:absolute;right:20px;top:20px;color:#94a3b8;font-size:10px;">已确认 / 已核验</div>
        <div class="chart" style="left:58px;top:58px;width:620px;height:146px;">
          <div class="gridline" style="top:0;"></div><div class="gridline" style="top:48px;"></div><div class="gridline" style="top:96px;"></div><div class="gridline" style="top:144px;"></div>
          <div class="bar-group" style="left:40px;"><div class="bar b1" style="height:78px;"></div><div class="bar b2" style="height:64px;left:58px;"></div><div class="blabel">普通票</div></div>
          <div class="bar-group" style="left:260px;"><div class="bar b1" style="height:52px;"></div><div class="bar b2" style="height:44px;left:58px;"></div><div class="blabel">学生票</div></div>
          <div class="bar-group" style="left:480px;"><div class="bar b1" style="height:30px;"></div><div class="bar b2" style="height:26px;left:58px;"></div><div class="blabel">VIP 通票</div></div>
        </div>
        <div class="legend" style="left:58px;top:208px;"><i style="background:#ff5a3c;"></i>已确认 <i style="background:#93c5fd;margin-left:16px;"></i>已核验</div>
      </div>
      <div class="card" style="left:780px;top:356px;width:412px;height:230px;">
        <div style="position:absolute;left:20px;top:18px;font-size:13px;font-weight:800;">报名状态分布</div>
        <div class="status-line" style="top:62px;"><span>已确认</span><b>986</b><div class="sbar"><i style="width:82%;background:#16a34a;"></i></div></div>
        <div class="status-line" style="top:106px;"><span>待确认</span><b>18</b><div class="sbar"><i style="width:10%;background:#f59e0b;"></i></div></div>
        <div class="status-line" style="top:150px;"><span>候补中</span><b>34</b><div class="sbar"><i style="width:18%;background:#7c3aed;"></i></div></div>
        <div class="status-line" style="top:194px;"><span>已取消</span><b>62</b><div class="sbar"><i style="width:22%;background:#94a3b8;"></i></div></div>
      </div>
      <div class="card" style="left:28px;top:592px;width:1164px;height:300px;overflow:hidden;">
        <div style="position:absolute;left:20px;top:16px;font-size:13px;font-weight:800;">报名名单</div>
        <div style="position:absolute;right:20px;top:18px;color:#2563eb;font-size:10px;">查看全部 →</div>
        <table class="table" style="position:absolute;left:0;top:40px;width:1164px;">
          <tr><th style="width:180px;">参与者</th><th style="width:150px;">票种</th><th style="width:150px;">报名状态</th><th style="width:210px;">票号</th><th style="width:150px;">核验状态</th><th>报名时间</th></tr>
          <tr><td><b>体验用户</b><div class="small">U1001</div></td><td>普通票</td><td><span class="badge badge-green">已确认</span></td><td>T2026103100286</td><td><span class="badge badge-green">已核验</span></td><td class="small">10-29 18:20</td></tr>
          <tr><td><b>林书言</b><div class="small">U1002</div></td><td>学生票</td><td><span class="badge badge-green">已确认</span></td><td>T2026103100312</td><td><span class="badge badge-green">已核验</span></td><td class="small">10-29 18:22</td></tr>
          <tr><td><b>周予安</b><div class="small">U1003</div></td><td>普通票</td><td><span class="badge badge-orange">待确认</span></td><td>—</td><td><span class="badge badge-gray">未核验</span></td><td class="small">10-29 20:41</td></tr>
          <tr><td><b>陈一诺</b><div class="small">U1004</div></td><td>VIP 通票</td><td><span class="badge badge-green">已确认</span></td><td>T2026103100088</td><td><span class="badge badge-red">未到场</span></td><td class="small">10-29 18:30</td></tr>
          <tr><td><b>赵清和</b><div class="small">U1005</div></td><td>普通票</td><td><span class="badge badge-gray">已取消</span></td><td>—</td><td><span class="badge badge-gray">未核验</span></td><td class="small">10-28 11:06</td></tr>
        </table>
      </div>
    </div>"""
    extra = """
    .kpi { position:absolute;width:170px;height:96px;background:#fff;border:1px solid #e9edf4;border-radius:14px;padding:14px 16px; }
    .kpi .k { color:#94a3b8;font-size:10px; }
    .kpi .v { color:#0f172a;font-size:23px;font-weight:800;margin-top:7px; }
    .kpi .t { color:#16a34a;font-size:9px;margin-top:2px; }
    .filter-bar { position:absolute;height:52px;background:#fff;border:1px solid #e9edf4;border-radius:12px; }
    .fake-select { position:absolute;top:12px;height:28px;line-height:26px;padding-left:10px;border:1px solid #e2e7f0;border-radius:7px;color:#64748b;font-size:10px; }
    .chart { position:absolute; }
    .gridline { position:absolute;left:0;width:620px;height:1px;background:#edf1f6; }
    .bar-group { position:absolute;top:0;width:120px;height:146px; }
    .bar { position:absolute;bottom:20px;width:30px;border-radius:3px 3px 0 0; }
    .bar.b1 { background:#ff5a3c; }
    .bar.b2 { background:#93c5fd; }
    .blabel { position:absolute;bottom:0;left:0;width:120px;text-align:center;color:#64748b;font-size:10px; }
    .legend { position:absolute;color:#64748b;font-size:10px; }
    .legend i { display:inline-block;width:8px;height:8px;border-radius:2px;margin-right:4px; }
    .status-line { position:absolute;left:20px;width:372px;height:24px; }
    .status-line span { position:absolute;left:0;top:3px;color:#64748b;font-size:10px; }
    .status-line b { position:absolute;right:0;top:2px;color:#0f172a;font-size:11px; }
    .status-line .sbar { position:absolute;left:70px;top:9px;width:210px;height:6px;background:#edf1f6;border-radius:3px; }
    .status-line .sbar i { display:block;height:6px;border-radius:3px; }
    .table { width:100%;border-collapse:collapse;table-layout:fixed; }
    .table th { height:34px;background:#f8fafc;color:#64748b;font-size:10px;font-weight:400;text-align:left;padding:0 10px;border-bottom:1px solid #edf1f6; }
    .table td { height:34px;padding:0 10px;border-bottom:1px solid #f1f5f9;color:#334155;font-size:9.5px;line-height:1.15; }
    .table tr:last-child td { border-bottom:none; }
    .table .small { color:#94a3b8;font-size:8.5px;line-height:1.1; }
    """
    return page(body, extra)


def screen_logs():
    body = sidebar("操作日志", "平台管理员", [("审核队列", "3"), ("活动管理", ""), ("用户权限", ""), ("操作日志", ""), ("数据统计", "")]) + f"""
    <div class="main">
      {topbar(False, "平台管理后台", "审核与治理 · 活动票务")}
      {header("操作日志", "保留 180 天 · 支持按条件组合查询", "")}
      <div class="filter-bar" style="left:28px;top:168px;width:1164px;">
        <span class="fake-select" style="left:14px;width:210px;">时间：近 7 天 ▾</span><span class="fake-select" style="left:236px;width:160px;">操作人：全部 ▾</span><span class="fake-select" style="left:408px;width:170px;">操作类型：全部 ▾</span><span class="fake-input" style="left:590px;width:250px;">对象 ID / 活动名称</span><span class="btn btn-primary btn-sm" style="position:absolute;right:12px;top:11px;width:74px;">查询</span>
      </div>
      <div class="card" style="left:28px;top:238px;width:1164px;height:594px;overflow:hidden;">
        <table class="table" style="position:absolute;left:0;top:0;width:1164px;">
          <tr><th style="width:120px;">时间</th><th style="width:110px;">操作人</th><th style="width:100px;">角色</th><th style="width:260px;">对象</th><th style="width:170px;">操作</th><th style="width:210px;">状态变化</th><th>结果</th></tr>
          <tr><td class="mono">20:41:06</td><td>周予安</td><td>参与者</td><td>报名 REG-20261031-0301</td><td>提交报名</td><td><span class="from">—</span> → <span class="to">待确认</span></td><td><span class="ok">成功</span></td></tr>
          <tr><td class="mono">20:38:12</td><td>体验用户</td><td>参与者</td><td>报名 REG-20261031-0286</td><td>确认报名</td><td><span class="from">待确认</span> → <span class="to">已确认</span></td><td><span class="ok">成功</span></td></tr>
          <tr><td class="mono">19:18:32</td><td>李敏</td><td>检票人员</td><td>电子票 T2026103100286</td><td>核验</td><td><span class="from">已确认</span> → <span class="to">已核验</span></td><td><span class="ok">成功</span></td></tr>
          <tr><td class="mono">19:16:44</td><td>李敏</td><td>检票人员</td><td>电子票 T2026103100088</td><td>重复核验</td><td><span class="from">已核验</span> → <span class="to">已核验</span></td><td><span class="fail">拒绝</span></td></tr>
          <tr><td class="mono">18:20:10</td><td>平台管理员</td><td>管理员</td><td>活动 EV-20261031-01</td><td>审核通过并发布</td><td><span class="from">待审核</span> → <span class="to">已发布</span></td><td><span class="ok">成功</span></td></tr>
          <tr><td class="mono">17:40:55</td><td>陈一诺</td><td>组织者</td><td>活动 EV-20261030-02</td><td>提交审核</td><td><span class="from">草稿</span> → <span class="to">待审核</span></td><td><span class="ok">成功</span></td></tr>
          <tr><td class="mono">16:12:03</td><td>平台管理员</td><td>管理员</td><td>活动 EV-20261101-03</td><td>驳回</td><td><span class="from">待审核</span> → <span class="to">已驳回</span></td><td><span class="ok">成功</span></td></tr>
          <tr><td class="mono">15:02:18</td><td>赵清和</td><td>参与者</td><td>报名 REG-20261028-0112</td><td>取消报名</td><td><span class="from">已确认</span> → <span class="to">已取消</span></td><td><span class="ok">成功</span></td></tr>
        </table>
        <div class="table-foot"><span>共 128 条日志 · 仅展示最近 8 条</span><span class="pager">上一页　<b>1</b>　2　3　下一页</span></div>
      </div>
    </div>"""
    extra = """
    .filter-bar { position:absolute;height:52px;background:#fff;border:1px solid #e9edf4;border-radius:12px; }
    .fake-select { position:absolute;top:12px;height:28px;line-height:26px;padding-left:10px;border:1px solid #e2e7f0;border-radius:7px;color:#64748b;font-size:10px; }
    .fake-input { position:absolute;top:12px;height:28px;line-height:28px;padding-left:10px;background:#f7f9fc;border:1px solid #e2e7f0;border-radius:7px;color:#a0a9b8;font-size:10px; }
    .table { width:100%;border-collapse:collapse;table-layout:fixed; }
    .table th { height:42px;background:#f8fafc;color:#64748b;font-size:10px;font-weight:400;text-align:left;padding:0 12px;border-bottom:1px solid #edf1f6; }
    .table td { height:60px;padding:0 12px;border-bottom:1px solid #f1f5f9;color:#334155;font-size:10px; }
    .table tr:last-child td { border-bottom:none; }
    .mono { color:#64748b;font-family:Consolas,monospace;font-size:10px; }
    .from { color:#94a3b8; }.to { color:#0f172a;font-weight:700; }
    .ok { color:#16a34a;font-weight:700; }.fail { color:#dc2626;font-weight:700; }
    .table-foot { position:absolute;left:0;bottom:0;width:100%;height:40px;line-height:40px;padding:0 14px;color:#94a3b8;font-size:10px;border-top:1px solid #edf1f6;background:#fff; }
    .pager { float:right;color:#64748b; }.pager b { color:#ff5a3c; }
    """
    return page(body, extra)


SCREENS = {
    "01_活动列表": screen_list,
    "02_活动详情_报名": screen_detail,
    "03_报名待确认_倒计时": screen_countdown,
    "04_我的报名_电子票": screen_my_registrations,
    "05_组织者_活动管理": screen_organizer,
    "06_管理员_审核": screen_admin,
    "07_检票_验票": screen_inspector,
    "08_名单_统计": screen_stats,
    "09_操作日志": screen_logs,
}

def main():
    SRC.mkdir(exist_ok=True)
    for name, func in SCREENS.items():
        html = func()
        (SRC / f"{name}.html").write_text(html, encoding="utf-8")
        print("wrote", name)

if __name__ == "__main__":
    main()
