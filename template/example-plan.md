# CSV export for reports

Add an Export CSV button to every report, and stream the rows so even the biggest report downloads without straining the server.

```summary
What you get | An **Export CSV** button on every report, using the filters you have on screen.
How | Rows **stream** from the existing report query into the download, 500 at a time.
Your call | Approve streaming, and say whether hidden columns go in.
```

## The problem

Reports can only be read on screen today. Mira needs last month's revenue in a spreadsheet, so they copy the table one page at a time: 40 pages, twenty minutes, and one missed page last week.

The catch is size. Most reports are small, but a few are large enough that building the whole file in memory would strain the server.

```bars How big reports get
Typical report | 2000 | 2,000 rows
Large report | 40000 | 40,000 rows
Largest today | 150000 | 150,000 rows | warn
```

## How it works today

The screen never loads a whole report. It asks for one page of 50 rows, so the server only ever holds a small slice. Step through it and watch what moves.

```flow Loading one page of a report
box screen 1,1 Report screen | your browser
box api 2,1 Reports API | checks access
box db 3,1 Database | report tables
step screen -> api [page 1]: The screen asks for page 1, with your filters.
step api -> db [50 rows, please]: The API checks you may see the report, then asks for 50 rows.
step db -> api -> screen [50 rows]: Fifty rows come back and are drawn. Nothing else was loaded.
```

## How it will work

One new endpoint and a CSV writer. The report query gets a streaming mode, so the server holds one batch at a time however big the report is.

```flow A CSV export, end to end
band 2,1 3,2 server: one batch in memory at a time
box screen 1,1 [changed] Report screen | Export CSV button
box api 2,1 [new] Export endpoint | checks access
box query 3,1 [changed] Report query | streaming mode
box db 4,1 Database | report tables
box writer 2,2 [new] CSV writer | 500 rows in, lines out
box file 1,2 Your download | grows as rows arrive
step screen -> api [GET .csv]: You press Export CSV. The browser asks the new endpoint for the file.
step api -> query [filters]: The endpoint checks access and passes on the same filters.
step query -> db [next 500]: The query asks for the next 500 rows, not all of them.
step db -> query -> writer [500 rows]: A batch goes straight to the CSV writer and is then dropped.
step writer -> file [lines]: The lines reach your download at once. Steps 3 to 5 repeat until the last row.
```

The same thing as a conversation, in time order:

```sequence Who talks to whom during one export
who browser Browser | yours
who api [new] Export endpoint | orbit-api
who db Database | report tables
step browser -> api [GET revenue.csv]: The request carries your session and the filters on screen.
step api -> api [check access]: The same check the screen uses.
step api -> db [open cursor]: A cursor keeps the query's place between batches.
step db -> api [500 rows]: One batch.
step api -> browser [CSV lines]: Sent on straight away.
step api -> browser [end]: The cursor is closed and the download finishes.
loop 4-5 until the last row
```

An export is always in one of these states, so a closed tab never leaves a cursor open:

```flow What can happen to an export
box start 1,1 [state] Asked for
box run 2,1 [state] Streaming
box done 3,1 [good] Finished | cursor closed
box stop 2,2 [bad] Stopped | cursor closed
link start -> run: access ok
link run -> done: last row sent
link run -> stop: tab closed, or 5 min
```

## Choosing how

Three things matter here, and only one option gets all three.

```overlap What each option gives you
set flat Memory stays flat
set now Download starts at once
set simple Nothing new to run or maintain
put flat C | email a link
put now+simple A | build the file
put flat+now+simple [pick] B | stream rows
```

## Scope and risks

| In | Out |
|---|---|
| CSV for every report | Excel files |
| The filters on screen | Scheduled exports |

- **A slow reader holds a database connection.** The export stops after five minutes.
- **Formulas in cells.** Values that start with `=` are quoted, so a spreadsheet does not run them.

## How it will be tested

- A 150,000-row export stays under 60 MB of server memory.
- A closed tab closes its cursor within a second.
- Someone without access to the report gets a 403, not a file.

## Steps

- [ ] Streaming mode on the report query
- [ ] Export endpoint and CSV writer
- [ ] Button on the report screen, with screenshots
- [ ] Memory test with the largest report

## Decisions

```decision approach
q: How should the file be made?
option a: Build the file, then send it | Simplest to write | Memory grows with the report, and the largest already fails
option b: Stream rows from the report query | Flat memory, starts at once, reuses the filters | Holds one database connection per export
option c: Background job that emails a link | Any size | A queue and email to run, and people wait
pick: b
because: The biggest report is already past the point where building the file fails.
```

```question hidden-columns
q: Should columns you have hidden on screen be in the file?
suggest: No, so the file matches what you see.
```
