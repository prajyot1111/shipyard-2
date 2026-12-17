# Every report can now be exported as CSV

The button is on every report. The largest one, 150,000 rows, downloads in eight seconds and the server never holds more than one batch.

```summary
What changed | An **Export CSV** button, one new endpoint, and a streaming mode on the report query.
Decided | Streaming. Hidden columns stay out of the file.
Left out | Excel files and scheduled exports, as planned.
```

## What changed

The report query used to return one page. It can now hand over batches until the rows run out. Follow one batch through:

```flow One batch, from the database to your download
box db 1,1 Database | report tables
box query 2,1 [changed] Report query | streaming mode
box writer 3,1 [new] CSV writer | quotes risky cells
box file 4,1 Your download
step db -> query [500 rows]: A batch is read through a cursor.
step query -> writer [500 rows]: It is turned into CSV lines. Cells starting with = are quoted.
step writer -> file [lines]: The lines are sent, and the batch is dropped before the next is read.
```

## Before and after

| | Before | After |
|---|---|---|
| Getting 2,000 rows out | copy 40 pages by hand | one click |
| Server memory, largest report | not possible | 45 MB |

```bars Server memory during an export
Building the file, measured for option A | 612 | 612 MB | warn
Streaming | 45 | 45 MB
```

## Differences from the plan

The stop after five minutes became ten. The largest report took six on the slowest test machine.

## How it works

One endpoint, one reader and one writer. `ReportStream` hands over 500 rows at a time from a database cursor, and `CsvWriter` turns each batch into lines and sends it before asking for the next.

**Why a cursor and not pages.** Pages can skip or repeat a row when the table changes halfway. A cursor sees one fixed picture.

## Tests

Eleven new tests, each seen to fail without the change.

## Not verified

Safari on a phone. The download was checked in Chrome and desktop Safari only.

## Risk

Low. Nothing that exists today changes unless you press the button.

## After this ships

### Tell the support team
Waits for: the release is live in production

Their help page still says to copy rows by hand. This text can replace it:

```copy Help page: exporting a report
Open the report and press Export CSV. The file has every row, and the columns you can see.
```

### Remove the old copy button
Waits for: two weeks without a problem

1. Delete `CopyRows.tsx` and its line in the report toolbar.
2. Turn off the `copy_rows` flag:
   ```sql
   UPDATE flags SET enabled = false WHERE name = 'copy_rows';
   ```

## Pull request

**Export any report as CSV**

Adds `GET /reports/:id.csv`. It streams rows from the existing report query in batches of 500, so memory stays flat.
