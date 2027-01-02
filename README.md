# Tourney

A portable desktop app for running **2–64 player** pool, darts, or tabletop
tournaments — no paper brackets required. Supports **Single Elimination**,
**Double Elimination**, and **Chip Tournaments**, automatically assigning
matches to open tables and saving after every action.

Download **Tourney.exe** (Windows 11 x64, portable, offline) from the
[Releases page](https://github.com/rumhamryan/tourney/releases). Because the
executable is unsigned, Windows SmartScreen may prompt on first launch.

![Tourney main menu](docs/images/main_menu.png)

- **Single Elimination** — One loss eliminates a player.
- **Double Elimination** — Two losses eliminate a player; winners' and losers' finalists meet in the grand final (with bracket reset if needed).
- **Chip Tournament** — Every loss costs one chip; players are randomly paired each round until one player with chips remains.

---

## Set up an event

![Annotated tournament setup screen](docs/images/tournament_setup.png)

1. **Tables (1–30)** — Set how many tables are available for automatic match assignment.
2. **Import Players…** — Load a `.txt` or `.csv` roster (replaces the current list).
3. **Player name** — Enter a player's name, then press `Enter` or click **Add Player**.
4. **Chip count** *(chip tournaments)* — Set starting chips (`1–10`) for the player being added or edited.
5. **Registered Roster** — Select rows to remove, or click a row in chip setup to edit their name or starting chips.
6. **Back to Menu** — Return to format selection without starting.
7. **Remove Selected** — Delete highlighted players from the roster (`Delete`).
8. **Start** — Choose where to save the tournament `.json` file and begin play.

<details>
<summary>TXT / CSV import format</summary>

Save as **UTF-8** `.txt` or `.csv`. One name per line works for all formats (chip tournaments default to **4 chips**):

```text
Alice
Bob
Charlie
```

To set starting chips (`1–10`, optional header), add a comma and count:

```csv
name,chips
Alice,6
Bob,4
Derek,3
```

Blank/duplicate rows, invalid chip counts, and entries past 64 players are skipped with a summary report.

</details>

---

## Elimination brackets

![Annotated double elimination bracket screen](docs/images/double_elimination_tournament.png)

1. **Live status & zoom** — `Ctrl+scroll` or pinch to zoom; click the percentage pill to reset to `100%`. **Duration** tracks elapsed time from the first table assignment (including breaks).
2. **Active match (green)** — Assigned to a table with a live match timer. Click the card to record the winner.
3. **Completed match** — Winner highlighted in emerald alongside the final match duration.
4. **Undo Last Action (`Ctrl+Z`)** — Reverts the last result, hold, resume, or withdrawal after showing a confirmation preview of restored tables.
5. **Players…** — Opens the roster overlay to put players on hold or withdraw them.
6. **Back to Menu** — Return to the main menu (progress is already auto-saved to the `.json` file).

---

## Chip tournaments

![Annotated chip tournament screen](docs/images/chip_tournament.png)

1. **Leaderboard** — Live chip standings with `Bye`, `Hold`, and `Out` badges.
2. **Active match (green)** — Click to pick the winner; the loser drops one chip and reaches `Out` at zero.
3. **On-hold match (amber)** — Paused while a player is away. Click the card directly to resume.
4. **Round selector** — Browse completed past rounds (read-only) or jump back to `(current)`.
5. **Completed this round** — Collapsible table of finished matches, sortable **Newest first** or **Oldest first**. When all matches finish, the next round pairs automatically.
6. **Undo Last Action (`Ctrl+Z`)** — Reverts the last result, hold, resume, or withdrawal after showing a confirmation preview.
7. **Players…** — Opens the roster overlay to put players on hold or withdraw them.
8. **Back to Menu** — Return to the main menu (progress is already auto-saved to the `.json` file).

<details>
<summary>Chip pairing & bye fairness rules</summary>

- New rounds avoid a player's most recent opponent (even across a bye), allowing a rematch only when required to finish a round fairly.
- Byes go to active players with the fewest previous byes, minimizing consecutive rematches and back-to-back byes.
- Played records and streaks exclude byes and forfeits.

</details>

---

## Recording results & managing players

Click any green table card to pick the winner — results auto-save and the next waiting match takes the open table immediately:

![Recording a match winner](docs/images/record_result.gif)

If a player steps away, open **Players…** → **Put on Hold** to free their table right away; click their amber card when they return to resume:

![Putting a player on hold and resuming](docs/images/hold_and_resume.gif)

- **Withdrawals** — Open **Players…** → **Withdraw…** to forfeit a player's remaining match (and remaining chips in chip tournaments). Undoable with `Ctrl+Z`.
- **Auto-save & resume** — Every action saves to the `.json` file shown in the header. Reopen any event from the main menu with **Load Tournament** (`Ctrl+O`), or save to a new path with `Ctrl+Shift+S`.

---

## Post-event recap

Once the final match finishes, Tourney opens a podium recap with sortable player records and full match history. In elimination events, toggle **View Bracket** / **View Recap** anytime, or press `Ctrl+Z` to undo the final result and return to play.

![Completed tournament recap](docs/images/tournament_recap.png)

---

## Keyboard shortcuts

| Action | Shortcut |
| --- | --- |
| Add player in setup | `Enter` |
| Remove selected players in setup | `Delete` |
| Undo last action | `Ctrl+Z` |
| Load tournament (main menu) | `Ctrl+O` |
| Save tournament as… | `Ctrl+Shift+S` |
| Close open modal | `Escape` |
