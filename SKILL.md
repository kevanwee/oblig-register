---
name: obligation-extraction
description: Extract dated or triggerable obligations from an executed contract, or review an amendment's impact on an existing obligations register. Preserve exact quotations, trace dependent dates, and publish evidence-linked updates only after review. Use for contract calendars, obligations registers, changed renewal or notice dates, and amended Business Day definitions.
---

# obligation-extraction

You are reading an executed contract and producing a register of obligations that a
person could be held to. The register is data (`schema/register.schema.json`); the
calendar and the markdown come from it mechanically.

For an **amendment to an existing register**, read
[references/amendment-review.md](references/amendment-review.md) first. That mode preserves
the old register, proposes source-backed changes and requires a decision before publication.
Do not rerun initial extraction and overwrite the existing register.

## Before you start

- Work only from the contract the user gave you or named. List the user's own folder to find it.
  Never use a file from a skills folder (`.claude/skills/` and similar): that is not their
  contract. If you cannot find the contract, ask.
- Run `obligreg` straight away; it is usually installed already. Only if the command is not found,
  install it with the Singapore calendar:
  `pip install "oblig-register @ git+https://github.com/kevanwee/oblig-register.git" "sg-deadline @ git+https://github.com/kevanwee/sg-deadline.git"`.
  If that is not possible, say so, and do not work out Business Day dates yourself.

## Workflow

### 1. Frame

Record `contract`, `parties` (exactly as defined in the contract), `effective_date`,
`expiry` (if fixed), `governing_law`. If the term is defined by reference ("36 months from
the Effective Date"), compute `expiry` and note the computation in a comment.

`expiry` is the **last day** of the term. A term of 24 months from 1 October 2026 that includes
1 October ends on 30 September 2028, not 1 October 2028. If the contract states the end date or
says how to count, follow it. If it is unclear, use the earlier date and say so in the report: a
notice given a day early is safe, and one given a day late is not. `obligreg validate` prints a
`check` line when the expiry falls on the anniversary.

### 2. Sweep the contract clause by clause

For every clause, ask: *does this require a party to do something, or refrain from
something, by a time or on a trigger?* If yes, create an obligation:

| Field | Rule |
|---|---|
| `id` | kebab-case, meaningful (`insurance-certificate`, not `ob-7`) |
| `obligor` / `obligee` | must match `parties` exactly |
| `category` | payment, delivery, notice, reporting, renewal, termination, insurance, compliance, confidentiality, data, ip, other |
| `description` | one line, imperative, what must happen |
| `clause_ref` | the clause number as printed |
| `verbatim` | **the operative words, quoted exactly.** Not a paraphrase. This is what makes the register checkable. |
| `trigger` | see below |
| `condition` | "only if ..." qualifiers |
| `consequence` | what the contract says happens on failure (cross-reference the clause) |
| `lead_days` | how far ahead a reminder should fire; default 14; longer for anything that needs internal approval |

Do not skip obligations because they are "standard". Confidentiality survival, insurance
maintenance, and audit rights are the ones that get missed.

### 3. Classify the trigger

- `fixed`: an explicit date in the contract.
- `relative`: "within N days after X" / "not less than N days before Y". `anchor` is
  `effective_date`, `expiry`, another obligation's `id`, or `event:<name>`. Use
  `business_days` only where the contract says Business Days (and check the definition).
  Use `months` where the contract says months; never convert months to days.
- `event`: runs from something that has not happened (termination, breach, change of
  control). Name the event; the register's `events:` map dates it later.
- `recurring`: periodic. Set `freq`; `day_of_month` if the contract fixes one; `start` and
  `until` if they differ from effective date and expiry. For "within five Business Days after
  the end of each month" or "by the 5th Business Day", set `business_day_of_month: 5`. Never
  put a Business Day count in `day_of_month`: the 5th Business Day is usually not the 5th.
  `start` and `until` limit the due dates, not the months reported on, so if the last report
  falls due after expiry, set `until` late enough to include it.

If a period is expressed in hours ("within 48 hours") use `event` and put the arithmetic
in `notes`.

### 4. Notice clause

Extract the notice clause into `notice_clause`: `clause_ref`, `verbatim`, `addresses` per
party, and one `methods` entry per permitted method with deemed-receipt parameters:

| Clause wording | Parameters |
|---|---|
| "on delivery" | `offset_days: 0` |
| "three days after posting" | `offset_days: 3` |
| "next Business Day after transmission" | `offset_days: 1, business_days: true` |
| "if sent after 5 pm, the next Business Day" | add `cutoff: "17:00"` |
| "if sent on a non-Business Day, the next Business Day" | `non_working_day_defers: true` |

These map directly onto `sg-deadline`'s `deemed_receipt_date` tool; use it to compute an
actual date when asked.

### 5. Validate and resolve

```bash
obligreg validate register.yaml
obligreg -j SG resolve register.yaml        # every deadline with its trace
obligreg -j SG render register.yaml         # markdown register
obligreg -j SG ics register.yaml -o register.ics
```

Read the resolve output. Anything UNRESOLVED is either an undated event (fine; say so) or
a missing calendar (install `sg-deadline`) or an error in the register (fix it). INCOMPLETE
means there is no public-holiday data for later years: the dates shown are right, but the rest
are missing. Tell the user which years. With `-j SG` the tool downloads the years the Ministry of
Manpower has published; a `warning:` line says if it could not. If the download failed, say that,
not that the holidays are unpublished. `ics` and `upcoming` list what they leave out on
`not in this output:` lines. Pass those on.

The last day to **give** a notice is not always a safe day to **send** it. Check it against the
notice clause. If it falls on a weekend or public holiday, or the clause treats late or
non-Business Day notices as received on the next Business Day, tell the user the last Business
Day before it, and the cut-off time. Say so too if "not less than N days" may mean clear days:
that is exactly one day before the date the tool gives, then the same weekend check. For example
Sunday 2 July becomes Saturday 1 July, so act by Friday 30 June. Do not recount by hand.

### 6. Report

Give the user: the markdown register, the list of undated event-triggered obligations,
and the `.ics` path. Flag any obligation whose `verbatim` you were not certain about.

## Rules

- `verbatim` is a quotation. If you cannot quote it, you have not found the obligation.
- Never compute a deadline in your head. Resolve with the tool and show its trace.
- Never omit an obligation because it looks unimportant. Omit only what is not an
  obligation (recitals, definitions, boilerplate with no performance).
- Where the contract is ambiguous about a trigger, record your reading in `notes` and
  flag it in the report.
