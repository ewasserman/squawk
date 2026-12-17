# Setting up squawk

This guide is for someone who wants to run squawk on their own machine, for
example to try it with a colleague. It takes about 10 minutes. You need a
colleague doing the same on another machine on the same network; one
machine on its own has nobody to talk to. If your colleague is on another network, you
also need a relay server that both of you can reach: see step 7.

## What you need

- macOS or Linux, on the same local network as your colleague (same office
  Wi-Fi or wired network; guest networks often block devices from seeing
  each other). On Linux you need a desktop session, because squawk shows
  you each message in a window before it is sent.
- uv: `uv --version`. If missing:
  `curl -LsSf https://astral.sh/uv/install.sh | sh` (or `brew install uv`).
  uv downloads a suitable Python by itself; you do not need to install one.
- Claude Code 2.1.224 or later, signed in: `claude --version`.

**Windows.** squawk runs on Windows itself, with Claude Code 2.1.234 or
later: follow this guide in PowerShell or Git Bash. If uv is missing,
`winget install astral-sh.uv` installs it. When the service first starts,
Windows Firewall may ask whether Python may be reached from your networks;
allow it for private networks, or your colleague's machine cannot connect
to yours. The README's "Windows" section has the details.

squawk is also expected to work inside WSL2
(Linux running in Windows), but nobody has tested it. If you want to try:
follow [the WSL trial](plan/wsl-trial.md) instead of this guide, and please
report what happened in
[issue #78](https://github.com/ewasserman/squawk/issues/78). Inside WSL2
you need WSLg for the dialog (it comes with Windows 11; on Windows 10 run
`wsl --update` in PowerShell) and a relay (step 7), because other machines
on the local network usually cannot reach Linux inside WSL2.

## 1. Install the `squawk` command

```bash
uv tool install --managed-python git+https://github.com/ewasserman/squawk
squawk --version     # prints the version, such as 0.5.0
```

`--managed-python` installs squawk on a Python that uv downloads. That
Python includes tkinter, which the confirmation dialog needs on Linux; the
Python that comes with a Linux system often lacks it.

If the shell says `command not found: squawk`, uv's folder for commands is
not on your PATH. Run `uv tool update-shell`, open a new terminal, and try
again.

## 2. Set up squawk

```bash
squawk setup --name "Your Name"
```

Use the name your colleague will know you by; they will type it to reach you.
This command:

- creates your key pair in `~/.config/squawk/` (the private key never leaves
  your machine),
- starts the squawk background service,
- adds two hooks to your Claude Code settings (`~/.claude/settings.json`; the
  old file is kept as `settings.json.squawk-backup`). They let each Claude
  Code session tell squawk it is open, so messages can be delivered into it,
- installs a squawk skill (`~/.claude/skills/squawk/`) that tells Claude how
  to send, reply and treat incoming messages.

You only run `setup` once per machine. If it prints warnings, read them: they
mean something in your settings would stop messages reaching your sessions.

**macOS network permission.** The first time the service looks for other
machines, macOS may ask whether your terminal (or Python) may "find and
connect to devices on your local network". Choose **Allow**. If you missed
the prompt, open System Settings → Privacy & Security → Local Network, turn
your terminal app on, then run `squawk daemon stop && squawk daemon start`.

**Linux firewall.** If a firewall is on (Ubuntu's ufw, Fedora's firewalld),
it may stop other machines from finding or reaching squawk. Allow incoming
mDNS (UDP port 5353) and incoming TCP on squawk's port, which
`squawk status` shows as "Port". With ufw: `sudo ufw allow 5353/udp` and
`sudo ufw allow <port>/tcp`. The port stays the same between runs when it
is free. A relay (step 7) needs no incoming connections.

## 3. Check you can see each other

Once both of you have done step 2:

```bash
squawk peers
```

You should see your colleague's name. If not, see "Troubleshooting" below.

## 4. Pair, once

Pairing makes each of you trust the other's key. Only paired contacts can send
you messages. Agree who goes first:

| Person A (waits) | Person B (connects) |
| --- | --- |
| `squawk pair --accept` | |
| | `squawk pair "A's name"` (within 2 minutes) |

Both screens then show a 6-digit code. **Compare the codes with each other** in
person or on a call, not over chat or email. If they match, both answer `y`. If
they differ, answer `n`: something between you is interfering.

Check it worked:

```bash
squawk contacts     # shows your colleague as "paired"
```

## 5. Use it from Claude Code

Start Claude Code as usual, in any project:

```bash
claude
```

Sessions that were already open before step 2 must be restarted once. Check
that squawk knows your sessions:

```bash
squawk sessions
```

Each session is labelled with its git repository and branch, for example
`api-server@main`. Your colleague's Claude can see the labels (not your
files or folders) of the sessions you allow, to pick the right one. Nothing
is allowed at first, so allow the projects you work on together:

```bash
squawk sessions --allow 'your-org/*'   # by the owner/repository of the git remote
squawk sessions --allow '*'            # or every session
squawk sessions --deny 'some-org/*'    # hide these even if allowed
```

`squawk sessions` shows each session's project and whether it is visible.
A session that is not visible cannot be listed or addressed by your
colleague, but can still send messages and get the answers. The README
describes the patterns.

Now try it:

- Ask Claude: *"ask <colleague's name> whether they are free for a call"*.
  Claude lists their sessions and picks one, or asks you which.
- A dialog shows you the message. You can edit the text, then choose
  **Send** or **Cancel**. Nothing is sent without this step unless you turn
  on auto-send (step 6).
- Your colleague's answer appears in the session that asked, by itself,
  marked as a message from another session.

A message that names none of your open sessions is not guessed at: it waits
in `squawk inbox` and your machine shows a notification (on Linux, only
when `notify-send` is installed: `sudo apt install libnotify-bin` on Debian
and Ubuntu). To have one session take
all such messages: `squawk sessions --catch-all <label>`.

## 6. Decide what your Claude does with incoming messages

By default, Claude shows you an incoming message and does not act on it. You
can let it answer one contact directly (you still confirm every reply in the
dialog):

```bash
squawk policy "Their Name" auto-answer   # Claude may answer this contact
squawk policy "Their Name" show-first    # back to the default
squawk auto-send "Their Name" on         # no confirmation dialog for this contact
squawk auto-send --default on            # no dialog for anyone without their own setting
squawk contacts                          # shows each contact's settings
```

## 7. Using a relay (colleague on another network)

A relay lets two services that cannot reach each other directly exchange
messages. Each service keeps a connection open to the relay; the relay holds
sealed messages it cannot read until the recipient's service fetches them.
When you and your colleague are on the same network, messages still go
directly and the relay is not used.

There is no public relay yet. For now, one of you runs a relay, either in
Docker for a trial (below) or properly, reachable from the internet, as
described in [Running a relay](running-a-relay.md), and you both use it.

**Set the relay**, both of you:

```bash
squawk relay set wss://relay.example.com
squawk relay status        # "Connected: yes"
```

Relays that limit who may use them need squawk 0.5.0 or later on both
sides; check with `squawk --version`, and upgrade with `uv tool upgrade
squawk`. An older version reports only "the relay did not accept our key".

If `squawk relay status` says the relay **needs sign-in**, the relay admits
people by their GitHub account: run `squawk relay login`, open the address
it prints, enter the code and approve. GitHub's page should ask only to read
your public profile; if it asks for anything more, deny it. If it says **not
permitted by this relay**, ask the person who runs the relay to add you.

`squawk setup --relay <url>` does the same during setup. A relay URL must
start with `wss://` (encrypted). Plain `ws://` is accepted only with
`--allow-plain`, for testing on your own network.

**Pair with an invite code** instead of `squawk pair --accept` (step 4):

| Person A | Person B |
| --- | --- |
| `squawk invite` | |
| Reads the invite code to B on a phone or video call | |
| | `squawk pair --code <the code>` (within 10 minutes) |

Both screens then show a 6-digit code. **Compare the codes on the call**,
where you can hear or see each other. Do not send them as a chat message or
email: the relay passed the pairing along and could be interfering. If they
match, both answer `y`; if they differ, answer `n`. The invite code works
once.

After that, everything in steps 5 and 6 works the same. If your colleague's
service is not running, a message waits at the relay for up to 7 days:
`squawk send` says "waiting at the relay", and `squawk status` and `squawk
relay status` count it under "Held at relay" until your colleague's service
fetches it and returns a receipt. `squawk contacts` shows the route to each
contact.

`squawk relay set --off` stops using the relay.

### Trying it with a relay in Docker

This runs a test relay on one machine (a Mac in the example), and has both
machines use it with discovery
on the local network turned off, so that every message really goes through
the relay. It needs Docker on the relay Mac and the squawk source:

```bash
# On the Mac that runs the relay (say Alice's):
git clone https://github.com/ewasserman/squawk && cd squawk
SQUAWK_RELAY_BIND=0.0.0.0 docker compose up -d relay
curl localhost:8765/healthz              # {"status":"ok",...}
ipconfig getifaddr en0                   # this Mac's address, e.g. 192.168.1.20
```

`SQUAWK_RELAY_BIND=0.0.0.0` lets other machines on the network connect;
without it the relay is reachable only from the Mac it runs on. The Docker
relay runs with `--access open`, so anyone who can reach it on your network
can use it; that is fine for a trial, not for a relay on the internet. If macOS
asks whether Docker may accept incoming connections, allow it.

Then on both machines, with the relay Mac's address:

```bash
squawk daemon stop
SQUAWK_NO_MDNS=1 squawk daemon start     # no discovery on the local network
squawk relay set ws://192.168.1.20:8765 --allow-plain
squawk relay status                      # "Connected: yes"
```

`--allow-plain` is needed because the test relay uses plain `ws://`. The
messages are still sealed end to end; what plain `ws://` exposes to the
network is who talks to whom. Start the service this way before opening
Claude Code: a session started first would start the service with
discovery on.

Now pair with `squawk invite` and `squawk pair --code` as above, and use
squawk from Claude Code as in step 5. To see a message wait at the relay,
have one person run `squawk daemon stop`, send them a message, then
`SQUAWK_NO_MDNS=1 squawk daemon start` (with discovery still off, so the
message has to come through the relay): it arrives within a few seconds.

When you are done, on both machines: `squawk relay set --off`, then
`squawk daemon stop && squawk daemon start` to turn discovery back on. On
the relay Mac: `docker compose down` (add `-v` to delete the relay's data).

## Useful commands

```bash
squawk status                  # service status, sessions, queued messages, relay
squawk relay status            # the relay and messages waiting there
squawk inbox                   # unread messages
squawk tail --pretty           # unread messages, then watch for new ones
squawk send "Their Name" "hi"  # send from the terminal
squawk block "Their Name"      # refuse a contact
squawk daemon stop | start     # stop or start the background service
```

The service is not started when your machine starts. The first Claude Code
session you open starts it, or run `squawk daemon start`.

## Updating

```bash
uv tool upgrade squawk
squawk daemon stop && squawk daemon start
```

Restart open Claude Code sessions so they pick up the new version.

## Troubleshooting

| Problem | What to do |
| --- | --- |
| `squawk peers` shows nobody | Check both machines are on the same network (not a guest network), the service is running on both (`squawk status`), and, on macOS, the Local Network permission is allowed or, on Linux and Windows, the firewall lets squawk through (step 2, and the README's "Windows" section). Then `squawk daemon stop && squawk daemon start` on both. Inside WSL2 this is expected: use a relay (step 7). |
| `pair` says the other person "is not waiting to pair" | They need to run `squawk pair --accept` first; it waits for 2 minutes. |
| `pair` cannot find the name | Use the exact name shown by `squawk peers`, in quotes if it has spaces. You can also give `host:port` from `squawk peers`. |
| Your colleague sees none of your sessions, or a message naming one waits in `squawk inbox` | `squawk sessions` shows `no` under VISIBLE for sessions your allow and deny lists hide. Allow their project: `squawk sessions --allow '<owner>/*'`. |
| `squawk sessions` lists no sessions | Restart Claude Code (sessions opened before `setup` are not registered). Check `claude --version` is 2.1.224 or later and that `/hooks` in Claude lists squawk's SessionStart hook. |
| `squawk relay status` says "Connected: no" | Check the URL and that the relay is running (`curl <host>:8765/healthz` for the Docker relay, from the same machine). The "Last error" line says why; the service keeps retrying. For the Docker relay on another machine, it must have been started with `SQUAWK_RELAY_BIND=0.0.0.0`. |
| `squawk relay set` refuses a `ws://` URL | Plain `ws://` is for testing only; add `--allow-plain`. |
| `pair --code` says the invite is unknown or expired | Invite codes work once, for 10 minutes. Ask for a new one (`squawk invite`). Both of you must use the same relay. |
| A message says "waiting at the relay" | The relay has it and your colleague's service has not fetched it yet, usually because it is not running. It is delivered when it starts, for up to 7 days. |
| `squawk sessions <name>` says they are offline | Their service is not connected to the relay. Messages still wait for them. |
| A message says "queued, not yet delivered" | The other service did not answer. It keeps retrying for up to 7 days; check `squawk peers` on both sides. |
| No dialog appears when Claude sends | Check `squawk contacts`: with auto-send on, no dialog is shown. Otherwise run `squawk send "Their Name" "test"` in a terminal and read the error. On macOS the dialog needs a logged-in screen session. |
| No dialog on Linux: "needs a desktop session" | The dialog is a window, so it needs a desktop session; it cannot be shown over SSH or on a server without a desktop. Run Claude Code in a terminal on the desktop. If `echo $DISPLAY` prints nothing there, your desktop has no X11 or XWayland display, which the dialog needs. |
| No dialog on Linux: "needs tkinter" | squawk is installed on a Python without tkinter. Install it again on a Python from uv: `uv tool install --managed-python --reinstall git+https://github.com/ewasserman/squawk`. Or install the system's tkinter: `sudo apt install python3-tk` on Debian and Ubuntu. |
| No dialog inside WSL2 | The dialog needs WSLg. In PowerShell: `wsl --update`, then `wsl --shutdown`, and open Ubuntu again. `echo $DISPLAY` inside Ubuntu should print `:0`. WSLg needs Windows 11, or Windows 10 version 19044 or later. |
| Claude says it cannot find `squawk` | Run `uv tool update-shell`, open a new terminal, and restart Claude Code. |
| Messages never appear in a session | Check `squawk sessions` shows it as reachable. Sessions started with `--dangerously-skip-permissions` hold each message for your approval, and the setting `crossSessionInbound: "refuse"` blocks them; messages then wait in `squawk inbox`. |
| Anything else | The service log is `~/.config/squawk/run/squawkd.log`; the hooks log to `~/.config/squawk/run/hook.log`. |

## Removing squawk

```bash
squawk uninstall --purge     # removes the hooks and skill, stops the service,
                             # deletes ~/.config/squawk (your key pair, contacts and messages)
uv tool uninstall squawk
```
