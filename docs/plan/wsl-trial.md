# Trial: squawk on Windows inside WSL2

squawk has no native Windows version. The plan for Windows (GitHub #71) is
that people run it inside WSL2, the Linux that Windows can run, where it
uses the same code as on Linux. That code is tested on Linux, in CI and in
a container with a virtual display. **Nobody on the project has a Windows
machine, so none of the steps below has been run.** Each is marked "Not yet
run". If you run them, please report what happened in
[GitHub issue #78](https://github.com/ewasserman/squawk/issues/78), step by
step, including the ones that worked. Problems found become tasks.

## What the Linux tests cannot show

Three things are different inside WSL2, and the trial is about them:

1. **The confirmation dialog through WSLg.** On Linux the dialog is a
   tkinter window on an X11 display. In WSL2 the display comes from WSLg,
   which shows Linux windows on the Windows desktop. Whether the dialog
   appears, comes to the front, takes typing and closes properly there is
   unknown.
2. **Claude Code's session inbox inside WSL.** squawk puts a message into a
   Claude Code session through a unix socket that Claude Code opens and
   names in the environment of its hooks. This is checked on macOS and
   Linux, not with Claude Code running inside WSL.
3. **The network.** WSL2 normally gives Linux its own network address
   behind the Windows machine, so other machines on the local network
   cannot connect to squawk and discovery does not find them. A relay is
   expected to work, because the connection to it goes outwards.

## What you need

- Windows 11, or Windows 10 version 19044 or later (WSLg needs one of
  these). Note the Windows version (`winver`).
- A colleague with squawk on another machine (macOS or Linux), and a relay
  both of you can reach. See [Running a relay](../running-a-relay.md), or
  "Trying it with a relay in Docker" in the
  [setup guide](../setup-guide.md) with the relay on your colleague's
  machine.
- A phone or video call with the colleague, for pairing.

In the steps, **W** is the person on Windows and **C** is the colleague.
Commands are typed in the Ubuntu terminal unless a step says PowerShell.

## Steps

### Installing

1. **Install WSL2 and Ubuntu.** In PowerShell, as administrator:
   `wsl --install -d Ubuntu`, restart if asked, create the Linux user.
   Then `wsl --update` and `wsl --version`.
   - Expected: `wsl --version` lists a "WSLg version". `wsl -l -v` shows
     Ubuntu with VERSION 2.
   - Not yet run.
2. **Check that WSLg shows a Linux window.** In Ubuntu: `echo $DISPLAY`,
   then `sudo apt update && sudo apt install -y x11-apps && xeyes`.
   - Expected: `DISPLAY` is `:0` and a small window with two eyes appears
     on the Windows desktop. Close it.
   - Not yet run.
3. **Install uv.** `curl -LsSf https://astral.sh/uv/install.sh | sh`, open
   a new terminal, `uv --version`.
   - Expected: prints a version.
   - Not yet run.
4. **Install Claude Code inside Ubuntu** (not the Windows version), as its
   documentation says for Linux, and sign in: `claude`, then
   `claude --version`.
   - Expected: 2.1.224 or later. `which claude` prints a path under
     `/home`, not under `/mnt/c`.
   - Not yet run.
5. **Install squawk on a Python from uv.**
   `uv tool install --managed-python git+https://github.com/ewasserman/squawk`,
   then `squawk --version`.
   - Expected: prints the version. (`--managed-python` matters: Ubuntu's
     own Python comes without tkinter, which the dialog needs.)
   - Not yet run.

### Setting up

6. **Set up without a relay first, to see the note.**
   `squawk setup --name "W"`.
   - Expected: it creates the identity, starts the service, adds the hooks
     and the skill, and prints a note that this is Linux inside Windows
     and that a relay is probably needed. No error.
   - Not yet run.
7. **Set the relay.** `squawk setup --relay <url>` (add `--allow-plain`
   for a `ws://` test relay), then `squawk relay status`. If it says it
   needs sign-in: `squawk relay login`.
   - Expected: "Connected: yes". The note about WSL is not printed this
     time. For `relay login`, note whether the address it prints can be
     opened in the Windows browser.
   - Not yet run.
8. **A session registers and gets its inbox.** In a git repository inside
   the Linux file system (under `~`, not `/mnt/c`), run `claude`. In
   another Ubuntu terminal: `squawk sessions`.
   - Expected: the session is listed with its label and as reachable. If
     it is not, send `~/.config/squawk/run/hook.log`.
   - Not yet run.
9. **The same from a Windows folder.** Start `claude` in a repository
   under `/mnt/c/...`, then `squawk sessions`.
   - Expected: also listed and reachable. Note if it is slower or fails;
     the Windows file system behaves differently for sockets and file
     modes.
   - Not yet run.

### Pairing and messages

10. **Pair through the relay.** C runs `squawk invite` and reads the code
    to W on the call. W runs `squawk pair --code <the code>`. Compare the
    6-digit codes and answer `y` on both sides. Then `squawk contacts`.
    - Expected: each shows the other as "paired", with the route through
      the relay.
    - Not yet run.
11. **The dialog appears, and Cancel sends nothing.** W runs
    `squawk send "C" "first line"`.
    - Expected: a window titled "squawk" appears on the Windows desktop,
      in front of the other windows, with the prompt, the text in an
      editable field, and the buttons Cancel and Send. Click Cancel: the
      terminal prints "Not sent: cancelled." and C gets nothing. Note
      whether the window came to the front or only showed in the taskbar,
      and how long it took to appear.
    - Not yet run.
12. **Edited text arrives.** W runs `squawk send "C" "first line"` again.
    In the field, go to the end, press Return, type `second line with é
    and 日本語`, click Send.
    - Expected: Return starts a new line and does not send. The terminal
      prints "Sent to C ...". C's `squawk inbox` shows both lines exactly,
      with the accented and Japanese characters. Note whether typing
      non-English characters into the field worked or whether they had to
      be pasted.
    - Not yet run.
13. **The other ways to close the dialog.** Three more sends: press
    Escape; close the window with its close button; press Control-Return.
    - Expected: "Not sent: cancelled." for the first two; the third
      sends.
    - Not yet run.
14. **Claude sends.** In the session from step 8, W asks Claude: "ask C
    whether they are free for a call".
    - Expected: the same dialog appears; after Send, C receives the
      message.
    - Not yet run.
15. **A message from the contact arrives in the session.** C asks their
    Claude to answer (or runs `squawk reply`).
    - Expected: the answer appears in W's session by itself, marked as a
      message from another session.
    - Not yet run.
16. **A message with no session to go to.** W closes all Claude Code
    sessions. C runs `squawk send "W" "anyone there?"`. W runs
    `squawk inbox`.
    - Expected: the message is in the inbox. Note whether a notification
      appeared on the Windows desktop; it is expected only if
      `notify-send` is installed (`sudo apt install libnotify-bin`), and
      may not appear even then.
    - Not yet run.

### When the dialog cannot be shown

17. **No display.** `DISPLAY= WAYLAND_DISPLAY= squawk send "C" "hello"`.
    - Expected: nothing is sent, and the error says the dialog needs a
      desktop session and, on WSL, WSLg.
    - Not yet run.
18. **No tkinter.** Only if you want to check the message: replace the
    installed squawk with one on Ubuntu's own Python,
    `uv tool install --no-managed-python --force git+https://github.com/ewasserman/squawk`,
    and run `squawk send "C" "hello"`. Afterwards put it back on a Python
    from uv:
    `uv tool install --managed-python --reinstall git+https://github.com/ewasserman/squawk`,
    and check that `squawk send "C" "hello"` shows the dialog again.
    - Expected: nothing is sent, and the error says tkinter is missing
      and how to install it (`sudo apt install python3-tk`).
    - Not yet run.

### The network

19. **Discovery on the local network, as WSL comes.** With C's machine on
    the same local network as the Windows machine: `squawk peers` on both.
    - Expected: neither sees the other. Messages between W and C still go
      through the relay (`squawk contacts` shows the route).
    - Not yet run.
20. **Discovery with mirrored networking** (Windows 11 22H2 or later
    only). In `%UserProfile%\.wslconfig` put

    ```
    [wsl2]
    networkingMode=mirrored
    ```

    then, in PowerShell, `wsl --shutdown`, open Ubuntu again,
    `squawk daemon start`, and `squawk peers` on both machines.
    - Expected: unknown. Note whether each side sees the other, and, if
      so, whether a message sent with the relay turned off
      (`squawk relay set --off` on both) arrives. Windows Firewall may
      ask about, or silently block, incoming connections.
    - Not yet run.

### Afterwards

21. **After closing and reopening WSL.** In PowerShell: `wsl --shutdown`.
    Open Ubuntu, start `claude` in the repository from step 8, then
    `squawk status`.
    - Expected: opening the session started the service again, the relay
      is connected, and the contact from step 10 is still there.
    - Not yet run.

## What to report

For every step: worked as expected, or what happened instead, with the
exact text of any error. Also: the Windows version, `wsl --version`, the
Ubuntu version (`lsb_release -d`), `squawk --version` and
`claude --version`. If something failed, the service log
(`~/.config/squawk/run/squawkd.log`) and the hook log
(`~/.config/squawk/run/hook.log`) help; check them for anything private
before posting.

## Results

None yet.
