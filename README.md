# deco-bedtime

**Choose when your kids' phones and tablets can use the Wi-Fi.** For homes with TP-Link Deco routers.

[中文说明](README.zh.md)

You set the times on a web page on your phone, for example "Anna's tablet: off at 21:30, back on at 6:30". The Deco then blocks that device at night and lets it back on in the morning. Other devices keep working. It is free, and there is no subscription.

<img src="docs/screenshot-en.png" width="380" alt="The page on a phone: one tab per child, with a switch for each device">

## What it does

- Different times for each day of the week, for each device
- Different times during school holidays; add as many holidays as you like
- Buttons to turn a device off or on right now, or give 30 more minutes
- One tab per child
- English and Chinese; follows your browser, with a switch at the bottom of the page

## Will it work with my Deco?

| | |
|---|---|
| Tested | Deco X50-5G, firmware 1.3.1 |
| Other models | Not tested |
| Will not work | Decos that do not answer on port 20001 |

The program uses the same connection as the Deco app, on port 20001 of the main Deco. Some newer firmware has moved to a different connection on port 30001, which this program does not support. The author of another project [reports this for the BE85](https://github.com/leewsimpson/ha-deco-guard#notes-and-limits) from firmware 1.3.0.

Check yours before you install, from a computer at home:

```bash
nc -vz <address of your main Deco> 20001
```

If the connection succeeds, it may work. If it is refused or times out, it will not.

If you try it on another model, please open an issue and say whether it worked.

## Good to know

- **This is not a TP-Link product.** It uses an unofficial connection that a firmware update could break. The first time, check on the device itself that web pages really stop loading.
- It does not unlock any paid Deco feature. It uses the normal "block device" function of the Deco, on a timer.
- It only controls your home Wi-Fi. It does not lock the screen, and it cannot stop mobile data or someone else's hotspot.
- A blocked device cannot reach anything on your home network either.
- **After a block, some devices need a tap on the Wi-Fi name to reconnect.** This happened with an Android phone.
- Set the "private" or "random" Wi-Fi address on the child's device to *fixed* for your network. If the address changes, the device is no longer recognised.
- If the program stops during the night, blocked devices stay blocked. Unblock them in the Deco app.
- If TP-Link rejects the login, the program stops trying so your account does not get locked. Fix the password and restart it.

## Install

You need a computer that is always on and on the same network as the Deco, such as a NAS or a Raspberry Pi, with Docker installed.

```bash
git clone https://github.com/zengtao227/deco-bedtime.git
cd deco-bedtime
cp .env.example .env    # fill in the passwords, time zone and addresses
chmod 600 .env
docker compose up -d --build
```

Then open `http://<address of that computer>:8092/` on your phone, log in and tap "Add device". A new device starts with its schedule switched off. Set the times, then switch it on.

Two settings in `.env` to take care of:

- `PROTECTED_MACS`: the Wi-Fi or network address (MAC) of the computer running this program, so you cannot block it by mistake.
- `DECO_SSH_FINGERPRINT`: lets the program check that it is talking to your Deco before it sends your password. Read it with this command and copy the part after `SHA256:`:

```bash
ssh-keyscan -p 20001 <address of your main Deco> 2>/dev/null | ssh-keygen -lf -
```

### Using it away from home

Do not open the port to the internet. Use a private network such as [Tailscale Serve](https://tailscale.com/kb/1312/serve). Set `URL_PREFIX` if you only want to forward one path.

## Your passwords and data

- The program needs your TP-Link account password and your Deco password. They stay in the `.env` file on your own computer and are only used to log in to your Deco.
- Device names, addresses and times are stored only on your own computer.
- The page has its own parent password. Wrong guesses make the next try wait, up to 30 seconds.
- Inside your home the page uses plain HTTP, so the parent password is not encrypted on your network. Put it behind HTTPS if that matters to you.
- Telegram messages about failures are optional and off by default.

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

Texts on the page are in `deco_bedtime/i18n.py`.

## License

[GPL-3.0-or-later](LICENSE). The message format of the app connection follows [pydeco-tmp](https://github.com/mthsg/pydeco-tmp) (MIT). [tplinkrouterc6u](https://github.com/AlexandrErohin/TP-Link-Archer-C6U) is used under the same license.
