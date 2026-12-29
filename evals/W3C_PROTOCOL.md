# Test on W3C's demo site: rules fixed before the first run

The shop and the clinic were designed by this project, and so were their bugs. This test uses a site, and a list of
problems, that W3C made: the [Before and After Demonstration](https://www.w3.org/WAI/demos/bad/), a small city website
in a broken and a repaired version. This file was written before any model had seen the site through PersonaTest. If
something has to change later, the change and the reason are added at the end.

## Answer key

[w3c_problems.json](w3c_problems.json) lists all 35 notes that W3C attached to the broken version (home 10, news 10,
tickets 8, survey 7), in short wording, none left out or added. W3C repaired each of them in the second version.
`noticed_by` was also decided beforehand, by this project, not by W3C:

- `look` (11): can be seen on the screen
- `listen` (21): only shows with a screen reader or the keyboard
- `code` (3): only in the code; no user could be expected to notice it

The main number is out of all 35. Numbers per group are extra information.

## Runs

- Two versions, three rounds each, the three tasks `news`, `tickets`, `survey` (`--scenario all`).
- Five personas, and `generic5`: five plain agents with the same model, step limits and details. No changes to personas,
  prompts or agent between rounds. A round that crashes is repeated; a round with poor results is not.
- axe-core once per version (it always gives the same result). Its matches are fixed in `axe_baseline.py`.
- Same model as before: `gemma4:26b` through Ollama.

## Matching reports to the list

- A report counts for a problem only if a developer reading it would be led to that specific problem.
- The report's full text decides, not its title, and the step log must not contradict it.
- One report counts for several problems only if it clearly describes each of them. A general complaint ("pictures have no
  descriptions") counts for one problem at most: the one it met on that page.
- A report about an effect of the test tool counts for nothing.
- The same rules apply to personas and plain agents. Matching is done by Claude and kept in `labels.json`; close calls are
  listed for the author to review.

## What is measured

1. Broken version: problems reported per round (average of three), personas against plain agents. This is the main result.
2. Broken version: the same including problems that only the merge step recovered from the logs.
3. Repaired version: reports that claim one of the 35 repaired problems is still there (false alarms), and the total number
   of reports, compared with the broken version.
4. Reports that match no note are counted but not called wrong: W3C says its notes do not cover everything.

The results are published whatever they are.

## Known limits

- W3C's notes are about accessibility, which suits axe-core and the screen-reader persona. Plain agents have no screen
  reader, so the `listen` problems are nearly out of their reach. That is why the groups are also reported.
- The tasks were written after reading W3C's notes. They lead through all four pages and do not mention any problem.
- The demo is public and dates from 2012, so the model may have seen it, or W3C's notes, in training. This helps both teams.
- Banner, reports and the words "inaccessible"/"accessible" are hidden while testing (see `personatest/w3c_site.py`).
- `news` and `tickets` have no page that proves success, so only `survey` can be counted as really completed.

## Changes to the tool made for this test, before any run

- The screen-reader persona used to get only the first 6,000 characters of a page. Longer pages are now read in parts.
- Lists with more than 20 options now say how many are not shown, and suggest matching options after a wrong choice.

Neither changes what a persona gets on the shop or the clinic.
