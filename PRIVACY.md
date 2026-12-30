# Privacy

Raxxla Hunter runs on your own computer. It has no account, no adverts, and nothing that tracks or counts you. Nobody gets a copy of your journals.

## What it reads

The journals and status files Elite Dangerous writes while you play. Hunter only reads them, and never changes them.

## What goes online

Every site you contact can see your internet address, as with any web page.

| When | Where | What is sent |
|---|---|---|
| Hunter opens, you press **Check for Updates** or **Illuminate** | raxxla.app | A request for the newest version number. Nothing about you |
| You press **Update and Restart** | GitHub | A request for the download |
| You open a page or press a button that needs community data | EDSM, Spansh, Canonn | The system, place or fleet carrier you are looking at |
| You press **Find on EDSM** on the Galaxy Map | EDSM | The names of the systems your squad, jobs and missions are about, when your journals don't know where they are. Not whose they are or why |
| Hunter opens for the first time, or you update the catalogue in Settings | Canonn, EDAstro, Google Sheets | A request for their public lists |
| You switch on the live carrier watch (it starts off) | EDDN | Nothing. It only listens |
| You ask to join a squad (optional) | raxxla.app | Your commander name, your squadron's name in game, and your computer's name. While you wait, Hunter asks every few minutes whether the squad has answered |
| You link Hunter to Lighthouse (optional) | raxxla.app | What you choose to send: see below |

**Lighthouse** is a separate website for squadrons. Without a link or a request to join a squad, none of this happens. With a link, Hunter sends your commander name, your squadron's name in game, your computer's name, and the things you press Send or Illuminate for: your profile, news of your squad's faction, the systems on your squad's list (your scans, where you landed there, how the system stood and when you were last there), the combat bonds for jobs you joined, and for Powerplay pushes you joined, your merits in that system and who holds it, and for pushes for a faction, what you did for that faction in that system and how the system stood. Where you are, for your profile or for distances only you can see, your notes and your deposits (exact spots, outlines, rig spots and mineral) go only if you tick them. Your squad can keep a list of commanders to track there: Hunter reports when and in which system you came across someone on it, with their ship, squadron tag, legal status and bounty, and how (you targeted them, they spoke in system chat, you fought, or you logged the place by hand in Hunter). Never what was said, and nobody who is not on the list. The faction news, your squad's systems, your place for distances and these reports can go by themselves if you switch that on, each with its own switch. While reports on contacts are on, Hunter also asks for that list every 5 minutes while you play, and while the squad's systems are on, for the list of systems every 30 minutes. [The full list](docs/lighthouse.md).

## How to switch it off

Untick **Let Hunter go online** when you install it. You can run the installer again to change your mind. Without going online Hunter has no community places, but everything from your own journals works.

To choose more exactly, or without the installer:

Put this in `%APPDATA%\raxxla-hunter\config.toml` and restart Hunter:

- `network_enabled = false` on the first line stops everything above.
- `[providers.updates]` with `enabled = false` under it stops only the version check. `edsm`, `spansh`, `canonn` and `lighthouse` work the same way, but updating the catalogue is only stopped by the first one.

## Where your things are kept

In `%APPDATA%\raxxla-hunter` and `%LOCALAPPDATA%\raxxla-hunter`, on your computer. Uninstalling Hunter leaves your saves there, so you can come back. Delete both folders to remove everything. To remove what Lighthouse has, use your profile on raxxla.app.

Questions: [open an issue](https://github.com/djmatusiak/raxxla-hunter-app/issues).
