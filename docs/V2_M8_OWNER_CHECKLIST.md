# v2.0.0 physical desktop checklist (owner-operated, CachyOS/KDE Wayland)

These rows need a real interactive session and were **NOT TESTED**
automatically (offscreen/hosted evidence is recorded separately and never
substitutes for them). Run on the candidate build in an isolated profile;
do not point them at production data. Tick, note date, and return results.

## Startup and window
- [ ] Cold start to interactive window (time it; target < 1 s warm)
- [ ] Window focus on open, keyboard navigation through My Apps
- [ ] Search responsiveness with a populated profile
- [ ] Close/reopen restores window state without duplicate timers/processes

## Themes and scaling
- [ ] Breeze Light: readable contrast, icons correct
- [ ] Breeze Dark: readable contrast, icons correct
- [ ] Display scaling 100% / 125% / 150%: no clipped text, high-DPI icons sharp

## Desktop integration
- [ ] Installed app appears once in the application menu (no AppInstall wrapper duplicates)
- [ ] KRunner finds the app by name
- [ ] Taskbar/dock groups it with its running window
- [ ] Dolphin "Open With" offers AppInstall for .deb/.rpm/.AppImage/.flatpak and installs via it
- [ ] Dolphin double-click dispatch for each supported type (note: intermittent failures here are a known open issue — record date/time and any journal output, do not just retry)
- [ ] Desktop shortcut launches the app independently of the manager window

## Session behaviour
- [ ] Logout/login: app still listed, launcher still works
- [ ] Reboot: app still listed and launches
- [ ] Suspend/resume: no frozen window, update check completes once

## Diagnostics
- [ ] `appinstall doctor` exit status matches what the screen shows
- [ ] `appinstall repair --dry-run` prints a plan and changes nothing

Return: pass/fail per row with dates. Failures: attach
`journalctl --user -b` excerpts around the failure time where relevant.
