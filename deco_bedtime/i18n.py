"""界面文字。代码里直接写中文，英文在这里查；漏翻的会显示中文，测试会检查有没有漏。"""

LANGUAGES = ("en", "zh")

ENGLISH = {
    # 通用
    "上网时间": "Kids' Wi-Fi time",
    "返回": "Back",
    "保存": "Save",
    "添加": "Add",
    "删除": "Delete",
    "其他": "Other",
    "没有保存：{reason}": "Not saved: {reason}",
    # 日子
    "今天": "today",
    "明天": "tomorrow",
    "周一": "Mon",
    "周二": "Tue",
    "周三": "Wed",
    "周四": "Thu",
    "周五": "Fri",
    "周六": "Sat",
    "周日": "Sun",
    # 登录
    "家长密码": "Parent password",
    "登录": "Log in",
    "密码不对": "Wrong password",
    "输错次数较多，请等半分钟再试": "Too many wrong attempts. Wait half a minute and try again",
    # 首页
    "添加设备": "Add device",
    "选择孩子": "Choose a child",
    "{on} 台都能上网": "{on} on",
    "{off} 台都断网了": "{off} off",
    "{off} 台断网，{on} 台能上网": "{off} off, {on} on",
    "没有设假期": "No holidays set",
    "{name}到 {last}：{stop} 到 {resume} 断网": "{name} until {last}: off {stop} to {resume}",
    "下次放假：{name} {first} 到 {last}": "Next: {name} {first} to {last}",
    "假期": "Holidays",
    "断网没成功，正在重试。着急请用 Deco App": "Could not turn off, retrying. In a hurry? Use the Deco app",
    "恢复没成功，正在重试。着急请用 Deco App": "Could not turn on, retrying. In a hurry? Use the Deco app",
    "正在断网…": "Turning off…",
    "正在恢复…": "Turning on…",
    "已断网，{when} 起按时间表": "Off, back to schedule {when}",
    "能上网，{when} 起按时间表": "On, back to schedule {when}",
    "已断网，{when} 恢复": "Off until {when}",
    "能上网，{when} 断网": "On until {when}",
    "已断网，要你手动打开": "Off until you turn it on",
    "能上网，定时没开": "On, schedule not active",
    "{name} 上网": "Internet for {name}",
    "改时间和名称": "Edit times and name",
    "延长 30 分钟": "30 more minutes",
    "还没有设备。": "No devices yet.",
    "添加一台": "Add one",
    "现在是手动断网，请先点“立刻恢复”": "Turned off by hand. Turn it on first",
    "定时没有打开，不需要延长": "The schedule is not active, nothing to extend",
    # 添加设备
    "现在连着 Wi-Fi 的设备": "Devices on Wi-Fi now",
    "请选择": "Choose",
    "设备名称": "Device name",
    "属于谁": "Belongs to",
    "列表里没有的话，先让那台设备连上家里 Wi-Fi，再刷新这一页。添加后定时是关着的，设好时间再打开。先把设备上家里 Wi-Fi 的“私有地址”设成固定，不然地址一变就管不住了。": (
        "Not listed? Connect the device to your home Wi-Fi and reload this page. "
        "The schedule starts switched off; set the times, then switch it on. "
        "First set the device's private (random) Wi-Fi address for your network to fixed, "
        "or it slips through when the address changes."
    ),
    "没连上 Deco，稍等几秒再打开这一页": "Could not reach the Deco. Wait a few seconds and reload",
    "这台设备不能添加": "This device cannot be added",
    "名字要 1 到 40 个字": "The name must have 1 to 40 characters",
    "“属于谁”最多 20 个字": "“Belongs to” can have at most 20 characters",
    # 时间表
    "按时间表自动断网": "Turn Wi-Fi off at these times",
    "晚上": "Evening",
    "停用": "Off",
    "恢复": "On",
    "{day}停用时间": "{day} off time",
    "{day}恢复时间": "{day} on time",
    "恢复时间比停用时间早，就是第二天早上恢复。": "If the on time is earlier than the off time, it means the next morning.",
    "不再管理这台设备": "Stop managing this device",
    "会先恢复上网，再从列表里去掉。设备地址 {mac}": "It is turned back on first, then removed from the list. Address {mac}",
    "时间表必须有 7 天": "The schedule must have 7 days",
    "时间格式不对，应为 23:00 这样": "Times must look like 23:00",
    "停用时间和恢复时间不能相同": "The off and on times cannot be the same",
    # 假期
    "{person} 的假期": "Holidays: {person}",
    "放假时晚上停用": "Holiday off time",
    "早上恢复": "On again",
    "{year} 年": "{year}",
    "{count} 段": "({count})",
    "放假": "Holiday",
    "{first} 到 {last}": "{first} to {last}",
    "删除 {name} {first}": "Delete {name} {first}",
    "加一段假期": "Add a holiday",
    "名称": "Name",
    "第一天": "First day",
    "最后一天": "Last day",
    "对 {person} 的所有设备生效。最后一天的晚上按平时的时间，因为第二天要上学。": (
        "Applies to all of {person}'s devices. The last evening uses the normal times, "
        "because the next day is a school day."
    ),
    "请填好假期的第一天和最后一天": "Fill in the first and last day",
    "假期最后一天不能早于第一天": "The last day cannot be before the first day",
    "假期名称最多 20 个字": "The holiday name can have at most 20 characters",
    # Telegram 提醒
    "[上网时间] {name} 断网连续失败 {failures} 次，程序会继续重试。着急的话请在 Deco App 里手动操作。": (
        "[Kids' Wi-Fi time] Turning off {name} failed {failures} times in a row. Still retrying. "
        "In a hurry? Use the Deco app."
    ),
    "[上网时间] {name} 恢复上网连续失败 {failures} 次，程序会继续重试。着急的话请在 Deco App 里手动操作。": (
        "[Kids' Wi-Fi time] Turning on {name} failed {failures} times in a row. Still retrying. "
        "In a hurry? Use the Deco app."
    ),
}


def translate(language: str, text: str, **values: object) -> str:
    if language == "en":
        text = ENGLISH.get(text, text)
    return text.format(**values) if values else text
