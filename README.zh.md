# deco-bedtime

**控制孩子的手机、平板几点能上网、几点断网。** 适合家里用 TP-Link Deco 路由器的人。

[English](README.md)

在手机网页上设好时间，比如“平板晚上 9 点半断网，早上 6 点半恢复”，到点 Deco 就会断开那台设备，早上再放行，家里其他设备不受影响。免费，不需要订阅。

<img src="docs/screenshot-zh.png" width="380" alt="手机上的页面：每个孩子一栏，每台设备一个开关">

## 能做什么

- 每台设备周一到周日各设一个停用和恢复时间，可以跨过午夜
- 按孩子设假期：一套假期时间，可以加很多段日期，过完自动回到平时
- 立刻断网、立刻恢复、延长 30 分钟
- 中文和英文界面，跟随浏览器语言，也可以在页面底部切换
- 按孩子分组显示；可以“添加到主屏幕”，像 App 一样打开

## 原理和限制

到点用 Deco App 的通道（主路由 20001 端口的 SSH，TP-Link 账号登录）把设备的 Wi-Fi 地址（MAC）拉黑，到点再解除。在线设备列表从本地管理接口读。

- 这是**非官方接口**，固件升级后可能失效。第一次用请在设备上亲自确认打不开网页。
- 不用本地网页接口拉黑：实测它只把设备写进名单，设备仍能上网。
- **恢复后，手机可能要手动点一下 Wi-Fi 才会重新连上**：实测安卓手机被拉黑后会把这个网络标成“已停用”。
- TP-Link 账号登录被拒后，程序不再重试，以免锁住账号；改好后重启容器。
- 只管家里的 Wi-Fi，不锁屏，也管不到手机流量和别人的热点。被断网的设备连家里局域网也用不了。
- 认的是 MAC，不是 IP，**不需要做地址预留**。但要在设备的 Wi-Fi 设置里把“私有地址 / 随机 MAC”改成固定，地址一变就管不住了。
- 停用期间服务如果坏了，设备会一直断着。这时用 Deco App 手动解除拉黑。
- Deco 同一时间只认一个管理会话。本服务只在状态变化和打开“添加设备”页时登录，冲突时自动重试。

开发时用的是 Deco X50-5G（固件 1.3.1），断网和解除已在手机上确认。其他型号没有试过。

主路由的 20001 端口连不上就用不了。有些新固件换成了 30001 端口的另一种连接方式，本程序不支持；另一个项目的作者[说 BE85 从固件 1.3.0 起就是这样](https://github.com/leewsimpson/ha-deco-guard#notes-and-limits)。安装前先在家里的电脑上试一下：`nc -vz <Deco 主路由的局域网地址> 20001`。

## 部署

需要一台一直开着、和 Deco 在同一局域网的机器（NAS、树莓派等），装好 Docker。

```bash
cp .env.example .env    # 填好密码、时区、监听地址和 PROTECTED_MACS
chmod 600 .env
docker compose up -d --build
```

然后用手机打开 `http://<机器的局域网地址>:8092/`，登录后点“添加设备”。新设备的定时默认关闭，设好时间再打开。

`DECO_SSH_FINGERPRINT` 用下面的命令读取，填 `SHA256:` 后面那一段：

```bash
ssh-keyscan -p 20001 <Deco 主路由的局域网地址> 2>/dev/null | ssh-keygen -lf -
```

`PROTECTED_MACS` 一定要填运行本服务的机器自己的 MAC，免得误把它断掉。

### 在外面使用

不要把端口直接开放到互联网。可以用 [Tailscale Serve](https://tailscale.com/kb/1312/serve) 这类私人网络。只想转发一个子路径时，设置 `URL_PREFIX`。

## 安全

- 家长密码连续输错会拉长等待，最多 30 秒；所有修改都要登录并校验 CSRF 令牌
- 局域网内默认是 HTTP，密码会明文经过家里的网络；介意的话放到 HTTPS 反向代理后面
- 设备名称、地址和时间表只存在本机的 SQLite 里

## 开发

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

## 许可证

[GPL-3.0-or-later](LICENSE)。App 通道的报文格式参考 [pydeco-tmp](https://github.com/mthsg/pydeco-tmp)（MIT）。依赖的 [tplinkrouterc6u](https://github.com/AlexandrErohin/TP-Link-Archer-C6U) 使用同一许可证。

与 TP-Link 没有关联。
