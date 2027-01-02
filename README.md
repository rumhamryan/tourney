# Tourney

Run a tournament without keeping a paper bracket or working out who plays next.
Tourney tracks players, assigns matches to tables, records winners, and saves
your progress as you go. It supports **2–64 players** in single elimination,
double elimination, or a chip tournament.

## Open the app

Download **Tourney.exe** from the [Releases page](https://github.com/rumhamryan/tourney/releases)
and double-click it. The portable app runs on **Windows 11 x64**. You do not
need to install Python or stay connected to the internet to use it.

Keep the executable wherever convenient. Your tournament saves are separate
files, so you can replace the executable when updating without losing an event.
The app is unsigned, so Windows may show a warning when you download or open it.

## Choose a tournament format

![Tourney main menu showing single elimination, double elimination, and chip tournament format cards](docs/images/main_menu.png)

| Format | How players are eliminated | What to expect |
| --- | --- | --- |
| **Single Elimination** | One loss eliminates a player. | Winners advance through one bracket until the final decides the champion. |
| **Double Elimination** | Two losses eliminate a player. | A first loss moves a player into the losers' bracket. The winners' and losers' finalists meet in the grand final. |
| **Chip Tournament** | Each loss costs one chip. A player with no chips is out. | Players are randomly paired each round. The last player with chips wins. |

## Set up your event

1. Choose a format from the main menu.
2. Set **Number of tables** (1–30) to the number you have available. Tourney assigns
   matches to those tables automatically.
3. Enter each player's name and click **Add**, or use **Import Players…** to
   load a list. You need **2–64 players**. For a chip tournament, also enter
   each player's starting chip count, from **1 to 10**.
4. Review the list and click **Start**. Choose where to save the tournament's
   `.json` file, then begin play.

**Duration** beside the player and table counts shows hours, minutes, and seconds
since the first table assignment. It includes breaks and time while the app is
closed. The timer stops when the tournament finishes, and the recap shows the
final duration. Older saves without timing data show **Unavailable**.

The suggested filename includes the date, time, format, and player count, such
as `20261108_193000_single_elimination_32_players.json`. Keep this file
somewhere you can find again; Tourney saves results to it throughout the event.

To remove players before starting, select their names and click **Remove
Selected**. In chip setup, click a player to edit their name or starting chips,
then click **Update Player**. Add any name still in the entry field before
clicking Start.

![Tournament setup screen with table stepper, player entry fields, and registered roster with starting chip counts](docs/images/tournament_setup.png)

### Import players from a TXT or CSV file

Click **Import Players…** on any setup page and choose a `.txt` or `.csv` file.
A successful import **replaces the current player list**, so import first and
make any final adjustments afterward.

For a simple list, put one name on each line:

```text
Alice
Bob
Charlie
```

This works for all three tournament formats. For chip tournaments, names
imported without a chip count start with **4 chips each**.

To specify starting chips, put a comma after each name, followed by the count:

```csv
name,chips
Alice,6
Bob,4
Charlie,4
Derek,3
```

The header is optional. Use whole-number chip counts from **1 to 10**; leave
the count blank to use **4**. Save the file as **UTF-8** with either a `.txt`
or `.csv` extension.

The import result reports how many players were added and which lines were
skipped. Duplicate names, blank names, invalid chip counts, extra columns, and
players beyond the 64-player limit are skipped while usable players are imported.
Review the result and the player list before starting.

An unreadable file, unsupported encoding, broken CSV quoting, or a file with no
usable players leaves your existing list unchanged.

## Run an elimination bracket

Look for matches showing **In progress** and a green table number. Send those
players to their assigned tables. When a match finishes, click its card and
select the winner's name in the result dialog. Tourney advances the winner,
updates the bracket, and assigns available matches to free tables. Use
**Ctrl+scroll** or touchpad pinch to zoom the bracket; when zoomed, click the
percentage badge in the top right to reset to **100%**.

Completed single and double elimination tournaments open a recap with a prominent winner's
podium in the top half of the window. Player records and match history stay in
the bottom half, side by side at 1080p and stacked in narrower windows.
In single elimination, semifinal losers share third place. In double elimination,
the deciding final establishes first and second place, and the last losers'
bracket loss establishes third. A required bracket reset must finish before the
recap appears. Use **View Bracket** to inspect the completed
draw and **View Recap** to return. Reopening a completed save also shows the recap;
undoing the final result restores the active bracket.
Player records sort by wins, with ties ordered by how far each player reached
in the bracket.

![Double elimination bracket with assigned tables, rounded match connectors, zoom indicator, and live timers](docs/images/double_elimination_tournament.png)

![Completed tournament recap showing the winner's podium, player records, and full match history](docs/images/tournament_recap.png)

## Run a chip tournament

Click an active matchup and select the winner. The loser loses **one chip**;
the winner keeps their current chips. A player who reaches zero is marked
**Eliminated**. Finished matches and forfeits in the current round move to a
collapsible **Completed this round** table beneath the active matchup grid
(defaulting to **Newest first**), while after every match in the round finishes
Tourney creates the next round's pairings automatically.

Use the dropdown beside **Matchups** to review past rounds in the same
completed-results table (defaulting to **Oldest first**), with a sort selector
to switch between **Newest first** and **Oldest first**. Past results are
read-only, and the leaderboard stays current. Select the round marked
**(current)** at the top of the list to resume entering results.

New rounds avoid a player's last played opponent, even if a bye fell between
their matches. A rematch is allowed only when needed to complete a round while
keeping byes fair, such as when only two players remain. Byes go to players with
the fewest previous byes among those still competing. Among equally fair draws,
Tourney minimizes consecutive rematches and then avoids back-to-back byes.
Existing pairings stay fixed when loading or resuming a saved round.

When a chip tournament finishes, the tournament screen becomes a recap with a
winner's podium above sortable player records and full match history. Podium
places follow elimination rounds, with tied players sharing a place and
withdrawn players excluded. The tables stay in the bottom half of the window,
side by side at 1080p and stacked in narrower windows. Reopening
a completed save shows the same recap; Undo Last Action returns to play when
the corrected tournament is no longer finished.

Played records and streaks exclude byes and forfeits. Match durations are measured
from table assignment to result entry, including breaks. Older untimed matches
display an unavailable duration.

![Chip tournament showing the ranked leaderboard, assigned tables, on-hold and waiting matches, and completed round table](docs/images/chip_tournament.png)

![In-window winner selection overlay over a blurred tournament backdrop](docs/images/winner_modal.png)

## Correct a result

If you picked the wrong winner, click **Undo Last Action** or press **Ctrl+Z**.
Review the confirmation: it shows which table assignment will be restored.
Stop any affected play before confirming, since undo can bring an earlier
match back onto a table.

## Put a player on hold

If a player steps away or is not ready when called to a table, click **Players…**,
select their name, and click **Put on Hold**.

- If the player is waiting, Tourney skips their match during table scheduling so
  other ready matches can take open tables.
- If the player is already assigned to a table, their active match is paused and
  unassigned immediately (resetting its start timer), freeing that table so the
  next ready match can start right away.

Held players appear as **On hold** in the roster, on match cards, on the chip
leaderboard, and in the tournament status banner. When they return, click their
held match card directly (if both players in the match are on hold, clicking the
card resumes both at once) or open **Players…**, select their name, and click
**Resume**. Hold and resume actions save automatically and can be reversed with
**Undo Last Action** (`Ctrl+Z`).

## Withdraw a player

If someone needs to leave, click **Players…**, select their name, and click
**Withdraw…**. Review the confirmation before withdrawing them: it explains
which match will end by forfeit, which table will become available, and whether
the withdrawal will decide the champion. Cancel leaves the tournament unchanged.

In single and double elimination, the player's completed results stay recorded.
Their opponent advances by **forfeit** when the next matchup is determined.
A withdrawn player will not be assigned another match in either bracket.

In a chip tournament, withdrawal forfeits **all remaining chips**. An unfinished
opponent wins by forfeit without losing chips. Other pairings stay intact, and
the withdrawn player is excluded from future rounds. When only one player with
chips remains, the tournament ends and that player is the champion.

The player remains visible as **Withdrawn**, distinct from **Eliminated**.
Withdrawals save automatically. To correct an accidental withdrawal, use
**Undo Last Action**; if other actions followed it, undo those first. Undo
restores the previous chips, pairings, and table assignments, so stop affected
play before confirming. There is no separate reinstatement action.

## Stop and resume later

Every result and undo is saved automatically to the tournament file shown on
screen. You can close Tourney and come back later.

To resume, open Tourney, choose **Load Tournament** from the main menu, and
select the event's `.json` file. Your bracket or chip round, table assignments,
and results return exactly as saved. Use Load Tournament to continue an event;
choosing a format and clicking Start creates a new one.

To save under another name or move the active save to a different folder,
press **Ctrl+Shift+S** on the tournament screen. Choose the new file; Tourney
will use that location for future automatic saves. Keep the `.json` file if
you move the event to another computer.

## Useful keyboard shortcuts

| Action | Shortcut on Windows |
| --- | --- |
| Add a player in elimination setup | Enter in the name field |
| Enter a chip player | Enter in the name field moves to chips; Enter in the chip field adds the player |
| Remove selected players in setup | Delete while the player list has focus |
| Undo the last action (result, hold, or withdrawal) | Ctrl+Z |
| Save the tournament under another name | Ctrl+Shift+S |
| Load a tournament from the main menu | Ctrl+O |
| Leave a winner dialog without recording a result | Escape |
| Move between controls | Tab / Shift+Tab |
