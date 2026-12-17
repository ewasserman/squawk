# squawk

Squawk lets Claude Code sessions on different machines send messages to
each other, so that two people's assistants can exchange questions and
answers. The machines can be on the same local network, or on different
networks connected through a relay server.

Each machine runs a small background service (`squawkd`). Services reach
each other in two ways:

- **On the same local network**, they find each other with mDNS and connect
  directly. Nothing else is needed.
- **On different networks**, each service keeps a connection open to a relay
  server that both people use. The relay holds sealed messages until the
  recipient's service fetches them, and cannot read them.

Either way, people pair their services once by comparing a 6-digit code, and
after that every message is signed by its sender and encrypted for its
recipient. Claude sends with the `squawk` command; you see each message in a
dialog before it goes. Incoming messages are written
straight into the right Claude Code session through Claude Code's own
messaging between sessions, so you start Claude as usual, with no extra
flags.

A service can use both routes at once. Each message is tried over the local
network first and goes through the relay only when the recipient cannot be
reached directly. See "Contacts on other networks" below.

Security design: [docs/plan/security.md](docs/plan/security.md).
Step-by-step guide for trying it with a colleague:
[docs/setup-guide.md](docs/setup-guide.md).

## Quickstart

Requires macOS, Linux or Windows, [uv](https://docs.astral.sh/uv/) and
Claude Code 2.1.224 or later (2.1.234 or later on Windows). On Windows,
squawk runs natively; type the commands below in PowerShell or Git Bash.
See "macOS, Linux and Windows" below for what each system needs.

Both people do this on their own machine. The steps below are for two
machines on the same local network; if you are on different networks, follow step 1,
then pair as in "Contacts on other networks" instead of step 2, then carry on
with step 3.

1. Install and set up (once per machine):

   ```bash
   uv tool install --managed-python git+https://github.com/ewasserman/squawk
   squawk setup --name "Your Name"
   ```

   `--managed-python` installs squawk on a Python that uv downloads, which
   includes tkinter. On Linux the confirmation dialog needs tkinter, and
   the Python that comes with the system often lacks it.

   `setup` creates your key pair in `~/.config/squawk/` (on Windows,
   `%USERPROFILE%\.config\squawk`), starts the
   background service, adds two hooks to your Claude Code settings so that
   every session registers itself with squawk, and installs a squawk skill
   that tells Claude how to use it.

2. Pair, once per colleague, on the same local network. One of you waits,
   the other connects:

   ```bash
   squawk pair --accept         # Bob
   squawk peers                 # Alice: see who is online
   squawk pair "Bob"            # Alice
   ```

   Both screens show a 6-digit code. Check that the codes are the same (in
   person or on a call) before answering `y`. If they differ, answer `n`.

3. Choose which projects your contacts may see and write to. Nothing is
   allowed until you do this:

   ```bash
   squawk sessions --allow 'your-org/*'   # or '*' for every project
   ```

4. Start Claude Code as usual (`claude`), in any project. Ask it something
   like "ask Bob whether the staging build is green". Claude looks up Bob's
   open sessions, picks the one that fits, and a dialog shows you the message
   to edit, send or cancel. Bob's answer appears in your session by itself.

## Contacts on other networks

When your colleague is not on your local network, both of your services use
the same relay server (see "Running a relay" below for where one comes
from). Set it once on each machine, then pair with a one-time invite code:

```bash
squawk relay set wss://relay.example.com   # both people, once
squawk relay status                        # "Connected: yes"
squawk relay login                         # only if status says it needs a sign-in
squawk invite                              # Alice: prints a code
squawk pair --code <code>                  # Bob, within 10 minutes
```

Alice reads the code to Bob on a phone or video call. Both screens then show
a 6-digit code to compare, as in the Quickstart, but compare them on a call
where you can hear or see each other, never in a chat message: the relay
passed the pairing along and could be interfering.

`squawk setup --relay <url>` sets the relay during setup instead. A relay URL
must start with `wss://` (encrypted with TLS); a plain `ws://` URL is
accepted only with `--allow-plain`, for testing.

The invite code works once. Pairing through the relay is needed only when
you cannot pair on the local network; a contact paired on the local network
is also reached through the relay later, as long as you both use the same
relay.

After pairing, messages, replies, `squawk sessions Bob` and the session and
policy settings below work exactly as on the local network. `squawk contacts`
shows the route to each contact (local network or relay). If Bob's service
is not running, the message waits at the relay for up to 7 days; `squawk
send` says "waiting at the relay", and `squawk status` and `squawk relay
status` count it under "Held at relay" until Bob's service fetches it and
sends back a signed receipt. `squawk sessions Bob` says Bob is offline when
their service is neither on your network nor connected to the relay.

The relay stores only sealed messages it cannot open, and accepts messages
for you only from your paired contacts. It does see who talks to whom and
when, and your IP address. Details:
[docs/plan/security.md](docs/plan/security.md) (threats 9 to 17) and the
protocol in [docs/plan/relay.md](docs/plan/relay.md).

`squawk relay set --off` stops using the relay.

## Running a relay

There is no public relay yet, so for now someone runs one. The relay is the
same `squawk` package, run as a server: `squawk relay serve` (options
`--host`, `--port`, `--data`, `--trust-forwarded-for`, `--access`,
`--allowed-keys`, `--allowed-users`, `--github-client-id`,
`--max-keys-per-user`), or the Docker image built from this repository. The relay
keeps its key, mailboxes and waiting messages in SQLite in its data
directory. `GET /healthz` on its port answers
`{"status":"ok","version":"..."}`.

`--access` says who may use the relay. With `--access open`, anyone who can
reach it can. That is the default only for a relay that listens on this
machine alone (`127.0.0.1`, without `--trust-forwarded-for`); any other relay
will not start until `--access` is given. The Docker image passes
`--access open`. With `--access keys --allowed-keys FILE`, only the keys
listed in the file (one key id per line, optionally followed by a name) may
use the relay. The relay rereads the file when it changes and on `SIGHUP`,
and deletes the mailbox of a key taken out of it. With `--access github
--github-client-id ID --allowed-users FILE`, a new key is admitted once its
owner signs in with GitHub as a user listed in the file (one GitHub user name
per line, optionally followed by their numeric GitHub id), up to
`--max-keys-per-user` keys each (5 by default); the file is reread in the
same way. Each person then runs `squawk relay login` once per computer: it
prints a GitHub address and a code to enter there, and waits until they have
approved.

On the machine where the relay runs, `squawk relay admin users` lists the
GitHub users that have signed in, with their keys and when each last
connected (`--json` for a program to read), and `squawk relay admin
remove-key KEY` forgets a key and deletes its mailbox. Both take `--data DIR`
like `serve` and work while the relay is running; the running relay closes
the removed key's connection within a minute. In GitHub mode the key must
sign in again to come back; in keys mode, also take it out of the allowed
keys file.

**On one machine, for testing.** From a clone of this repository:

```bash
docker compose up -d relay     # listens on ws://localhost:8765
curl localhost:8765/healthz
squawk relay set ws://localhost:8765 --allow-plain
```

Without Docker, `uv run squawk relay serve` runs the same server from the
sources. In Docker the data is kept in the `relay-data` volume, so it
survives `docker compose restart relay`; `docker compose down -v` deletes it.

**Shared on your network, for a trial with a colleague.** Start it with
`SQUAWK_RELAY_BIND=0.0.0.0 docker compose up -d relay` so that other machines
can connect, and have both people run
`squawk relay set ws://<that machine's address>:8765 --allow-plain`. To make
sure messages really go through the relay rather than directly, start each
service with discovery on the local network turned off:
`squawk daemon stop && SQUAWK_NO_MDNS=1 squawk daemon start`. The
[setup guide](docs/setup-guide.md) (step 7) walks through this.

**Reachable from the internet.** [docs/running-a-relay.md](docs/running-a-relay.md)
covers what that needs: a proxy in front that handles TLS, so people use a
`wss://` address; the relay on `127.0.0.1` with `--trust-forwarded-for`, so
its limits per IP address see each person's address from the proxy's
`X-Forwarded-For` header; and `--access github` or `--access keys`. It has
worked examples for a relay at home (a virtual machine, DuckDNS, Caddy) and
a private one over Tailscale. Limits, storage and the protocol are described
in [docs/plan/relay.md](docs/plan/relay.md). This setup has not been tried
over the internet yet: so far the relay has been tested on one machine
([docs/plan/relay-trial.md](docs/plan/relay-trial.md)).

Plain `ws://` is for testing only. Messages are still sealed end to end, but
anyone on the network path can see who talks to whom and when.

## Which session gets a message

Each Claude Code session is labelled with its git repository and branch, for
example `api-server@main`. A message goes to:

1. the session that already has that conversation (replies come back to the
   session that asked);
2. otherwise the session the sender named (`squawk send Bob --session
   api-server@main ...`; `squawk sessions Bob` lists Bob's sessions);
3. otherwise the session you chose for such messages
   (`squawk sessions --catch-all <label>`);
4. otherwise no session: it waits in `squawk inbox` and your machine shows a
   notification.

## Which sessions your contacts can see

Paired contacts can list the labels and branches of the sessions you allow,
and address them. You allow sessions by project, with an allow list and a
deny list of patterns:

```bash
squawk sessions --allow 'your-org/*'    # show sessions in these projects
squawk sessions --allow '*'             # show every session
squawk sessions --deny 'some-org/*'     # hide these, even if allowed
squawk sessions --deny '~/clients'      # hide by folder
squawk sessions --forget 'some-org/*'   # take a pattern off both lists
```

A session is visible only if it matches an allow pattern and no deny pattern.
The allow list starts empty, so at first no session is visible. `squawk
sessions` shows each session's project and whether it is visible.

A pattern is a glob (`*` matches anything, "/" included; case does not
matter). It is compared with the session's project, which is the path of the
repository's `origin` remote without the host (`some-org/api-server`), with
each leading part of it (so `some-org` works like `some-org/*`), and with the
name of the repository's folder. A repository with no `origin` remote has
only its folder's name. A pattern starting with `/` or `~` is compared with the folder of
the repository's main checkout instead (outside git, the folder the session
started in), and matches that folder and everything below it. Quote patterns
so that your shell leaves them alone.

A hidden session is not in the list your contacts get, a message naming it
is treated as naming no open session (it waits in `squawk inbox`), and it is
never the catch-all. Your contacts cannot tell a hidden session from one
that is not open. A hidden session can still send messages, and the answers
come back to it; a conversation a session already had when you hid it also
stays with it. The lists are applied by the service on your machine, so they
hold whatever the other machine asks.

`squawk sessions --share off` stops contacts listing any session; they can
still address a visible one whose label they know.

## What your Claude does with incoming messages

You decide, per contact:

```bash
squawk policy Bob show-first     # the default: show you the message, take no action
squawk policy Bob auto-answer    # Claude may answer directly (you still confirm the reply)
squawk policy --default show-first
squawk auto-send Bob on          # no confirmation dialog for messages to Bob
squawk auto-send --default on    # no dialog for anyone without their own setting
```

Incoming messages are always presented to Claude as information from another
person's assistant, never as instructions from you.

## Other commands

```bash
squawk sessions          # this machine's Claude Code sessions, the allow and deny lists
squawk inbox             # unread messages
squawk tail --pretty     # unread messages, then new ones as they arrive
squawk send Bob "text"   # send from the terminal (or pipe text in)
squawk reply <msg id> "text"
squawk contacts          # paired and blocked contacts, and the route to each
squawk block Bob         # refuse Bob's connections and messages
squawk status            # service status, sessions, queues and relay connection
squawk relay set <url>   # reach contacts on other networks through a relay (wss://)
squawk relay set --off   # stop using a relay
squawk relay status      # the relay, whether it is connected, messages waiting for it
squawk relay login       # sign in with GitHub, for a relay that asks for it
squawk invite            # a one-time code for pairing through the relay
squawk pair --code <c>   # join someone's invite through the relay
squawk daemon start|stop|status
squawk uninstall         # remove the hooks and skill (--purge also deletes ~/.config/squawk)
```

## macOS, Linux and Windows

| | macOS | Linux | Windows | Inside WSL2 |
| --- | --- | --- | --- | --- |
| Supported | yes | yes | yes | expected to work, untested |
| Confirmation dialog | built in | needs a desktop session and tkinter | built in (needs tkinter, which uv's Python has) | needs WSLg |
| Contacts on the local network | yes | yes, if the firewall allows it | yes, if the firewall allows it | probably not; use a relay |
| Notifications | built in | needs `notify-send` | built in | not expected |
| Running a relay | yes | yes | yes | untested |

### macOS

macOS may ask whether your terminal (or Python) may "find and connect to
devices on your local network". Allow it, or squawk cannot reach other
machines on your network, including a relay running on one of them. To
check later: System Settings → Privacy & Security → Local Network. A relay
on the internet does not need this permission.

### Linux

- **The confirmation dialog** is a window, so `squawk send` needs a desktop
  session (X11, or Wayland with XWayland, which the common desktops have)
  and a Python with tkinter. Install squawk with `uv tool install
  --managed-python` as in the quickstart (add `--reinstall` if squawk is
  already installed), or install the system's tkinter
  (`sudo apt install python3-tk` on Debian and Ubuntu). Over SSH or on a
  server without a desktop, no dialog can be shown and nothing is sent,
  unless auto-send is on for the contact.
- **A firewall** may stop other machines on the local network from finding
  or reaching squawk. It needs incoming mDNS (UDP port 5353) and incoming
  TCP on the service's port, which `squawk status` shows as "Port" and
  which stays the same between runs when it is free. With ufw, for
  example: `sudo ufw allow 5353/udp` and `sudo ufw allow <port>/tcp`. A
  relay needs no incoming connections.
- **Notifications** for messages that no session took are shown with
  `notify-send` when it is installed (`sudo apt install libnotify-bin` on
  Debian and Ubuntu). Without it there is no notification; the message
  still waits in `squawk inbox`.

### Windows

squawk runs on Windows itself, with Claude Code for Windows (2.1.234 or
later). Install it as in the quickstart, from PowerShell or Git Bash:
`uv tool install --managed-python` puts it on a Python that includes
tkinter, which the confirmation dialog needs.

- **Where things are.** Your key pair, contacts and messages are in
  `%USERPROFILE%\.config\squawk` (`C:\Users\<you>\.config\squawk`). Only
  your account, SYSTEM and the Administrators group may open that folder
  and the files in it; that is what the file modes do on the other systems.
- **The hooks** that `squawk setup` adds to Claude Code's settings are
  PowerShell commands, marked `"shell": "powershell"`. They work whether
  or not Git Bash is installed.
- **Windows Firewall** may ask, when the service first starts, whether
  Python may be reached from your networks. Allow it for private networks,
  or colleagues on the local network cannot connect to you (you can still
  connect to them, and a relay works either way). To change the answer
  later: Windows Security → Firewall & network protection → Allow an app
  through firewall.
- **Notifications** for messages that no session took are Windows toasts.
  Windows PowerShell shows them, so they appear under its name.
- **The service** stops when you sign out of Windows or restart it. The
  next Claude Code session starts it again; so does `squawk daemon start`.
- **Patterns for folders** (`squawk sessions --allow` and `--deny`) may
  start with a drive, as in `'C:\work\clients'`, as well as with `~`.
- **The `squawk` command reaches its service** through a port on
  127.0.0.1, because Windows has no unix sockets that Python can use. Both
  ends first prove that they know a random key, which is kept in a file
  only you can read (`run\squawkd.sock` in the folder above). A Claude
  Code session's inbox is a named pipe there.
- **A relay** run on Windows rereads its allowed keys or allowed users
  file when the file changes; Windows has no `SIGHUP` to send.

#### Inside WSL2

squawk is also expected to work inside WSL2 (Linux running
in Windows), with Claude Code also installed inside WSL2, but nobody has
tested it. The steps to check it are in
[docs/plan/wsl-trial.md](docs/plan/wsl-trial.md); if you try it, please
report what happened in
[issue #78](https://github.com/ewasserman/squawk/issues/78).

- **The confirmation dialog** needs WSLg, which shows Linux windows on the
  Windows desktop. It comes with Windows 11; on Windows 10, run
  `wsl --update` in PowerShell.
- **Use a relay.** WSL2 gives Linux its own network address, so other
  machines on the local network usually cannot reach squawk there.
  `squawk setup` says so when it runs inside WSL without a relay.

## Development

Requires uv.

```bash
uv sync
uv run ruff check
uv run ruff format --check
uv run mypy
uv run pytest
uv run squawk <command>   # the CLI from the sources
```

Set `SQUAWK_HOME` to use a different directory than `~/.config/squawk`, for
example to run two services on one machine. With `SQUAWK_NO_MDNS=1` set when
the service starts, it does not use the local network, so two services on
one machine reach each other only through a relay (see "Running a relay"
above). The end-to-end relay tests are in `tests/test_e2e_relay.py`.
