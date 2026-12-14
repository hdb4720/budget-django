## Next
1. BUD-007 - A dedicated Add Budget button

## Roadmap
### CAT-001 - Transfer Categories available before their first transaction
- This is especially important for budgeting transfers to an account whose bracketed category has never been imported.
- For account categories, Budget can generate the exact name: [Account.name]
- Reuse an existing exact category path; never create a duplicate.
- Verify that the importer reuses the planned category when its
  first Quicken transaction arrives.

### CAT-002 - Add new Category before receipt of first transaction
- This is especially important for budgeting a new category anticipated in the future
- For income or expense categories should allow designation under an existing category path: Allow selection of existing Living:Auto when creating Living:Auto:Repairs
- Reuse an existing exact category path; never create a duplicate.
- Verify that the importer reuses the planned category when its
  first Quicken transaction arrives.

## Backlog
### BUD-007 - A dedicated Add Budget button
- It should open a blank form with sensible defaults, without requiring an existing row. “Create from this budget” can remain useful for copying.

### BUD-005 - Autogenerate Next Period
- Provide a means to roll current budget to the following period

### BUD-006 - Review and document the Budget Manager code together

### IMP-001 (formerly BUD-004) — Quicken Importer

Status: Integrity iteration implemented; final cleanup/checkpoint pending.

Implemented and verified:
- Database uniqueness for transaction identity, including seq
  and transactions without a category.
- Duplicate identities detected before dictionary construction.
- Atomic reconciliation, posting, and validation.
- Serialized imports.
- Database read-back verification before commit.
- Footer arithmetic and inflow/outflow/net validation.
- Beginning and closing balance validation across all Budget accounts.
- Visible balance-validation results.
- 26 passing automated tests.
- Full and Current Period reports checked against Quicken.

Remaining:
- Replace temporary prints with configured diagnostic logging.
- Complete Git checkpoint.
- Broader display and handling improvements under Budget Manager.
- Explicit support and tests for legitimately empty reports.
- Automated coverage for additional malformed-file cases.

Known limitations:
- Original intermittent duplicate-insertion cause remains unresolved.
- Balance validation assumes the report includes all Budget accounts.
- The supplied Quicken export contains no independent transaction count.

### USR-001 Add Read-Only-Budget Manager Access

## Decisions needed

### DEC-001 - Clickable Actual

- Show all transactions matching the filters, or only the amounts allocated to that particular budget? A transaction may be partially allocated.
    - Open a Transaction Form (TXN-001) with filter set to either Account or Catgeory depending on row type clicked.
    - Transaction Form will reflect full value of each Transaction, not adjusted or adpated to Budget row.

**Status:** Decided — display full transaction amounts.

### DEC-002 - Account filter

- A Manager row can represent multiple accounts. “Mixed” must include those accounts rather than be mistaken for Unassigned.
    - See DEC-001

### DEC-003 - Custom date range

- Once the dates change, the displayed transaction total may differ from the Actual originally clicked. Show the selected dates and total clearly.
    - See DEC-001

### DEC-004 - Default Settings

- Should refresh retain current settings, while a fresh tab loads saved defaults? This preserves our existing refresh behavior.
    - Yes. We should retain within a session whatever configuration or defaults has been applied by the user. A new session to begin with the defined defaults.
    - Questions:
        - Should this be referred to as "deafults" or "configuration"?
        - What exactly qualifies as a "new session"?

### DEC-005 - Always-visible controls

- Start with a collapsible panel in one fixed location. Treat movable placement as a separate enhancement.
    - Agreed
    - My view on this is that the current existing Settings be redefined as Configuration and establishes the default settings when ever a new session is started. Once the user has accessed the app and preloaded the configuration that a series of radio and field entry allow the user to "quickly" switch back and forth between available options:
        - Account field with dropdown
        - Category field with dropdown
        - Budget Type with dropdown
        - Phantoms field with dropdown
        - Future budgets radio
    - These settings should be retained for the duration of the session

### DEC-006 - Transfer budgets

- Link the two sides so updating or deleting a transfer keeps both sides consistent.

    - Create: create two linked budget rows.
    - Update: update both linked rows consistently.
    - Delete: delete both linked rows.
    - If a regular Budget is updated into a transfer Budget
        - Delete Regular Budget
        - Create Transfer Budget as New Transfer Budget

## Completed

### BUD-000 - Finalize Budget Manager

- Add change notification
    - Add a Success/Failure message when budgets are created, update or deleted
- Add backdating warning
    - Add a warning prompt if budgets are backdated
    - No prompt if past budget is updated, but due date is not changed
- Fix Account Balances
    - Need to change current driver from budgets to details to gain access to individual budgets
    - Need to add Actual/Difference to Balance rows.
    - Running Total needs to reflect Current Account Balance summed with
        - Difference rather then Amount
        - Add Unbudgeted section
- Fix Selector to top of screen
- Add phantom controls
    - Any activity ever in category
    - Any activity in current period
    - None
- Add “current sort” to session properties
- Repair error  accountbalance when budget.accountid=None
    - File      "C:\Users\hdb47\OneDrive\Source\Budget\Django\budget\budget\services\account_balance.py", line 98, in <lambda>
    group["type_label"].casefold(),
    ^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    AttributeError: 'NoneType' object has no attribute 'casefold'

### TXN-001 - Transaction form

- Provide a means to display the Transaction table
    - Account
    - Category
    - Date
        - Default - Current Period
        - Allow user to specify any date range
            - Current Period
            - Current Month
            - Current Year
            - Specific Date
            - Custom Date Range
    - Amount
    - Description
    - Memo
    - Filters
        - Account
        - Category
        - Date
        - Amount
        - Description
        - Memo
    - Discussion
        - retain the investigation while navigating; Reset restores its starting context.


### BUD-002 - View Transaction Details

- Provide clickable fields to open a Transaction Review form (TXN-001)
- Functionality
    - Make Actual a clickable field
    - Upon click open a Transaction Modal



### BUD-001 - Controls

- Default Settings
    - Reassign current Settings as Default Settings
        - New session loads Default Settings from Configuration
    - Add budget-manager configuration properties
    - Add a default scheme setting to replace schemes.first() during initial selection.
- Current Settings
    - Always on
        - Provide a collapse option
    - Radio buttons and Dropdowns on left side margin
        - Could also look at top row margin below Options menu

### BUD-003 - Budget account transfers

- If an Account is chosen as Category on a Budget row
    - Generate two Budget rows that schedules a dated transfer with a source account, destination account, and amount.
    - Include the withdrawal and deposit in each account’s funding projection.
    - Select two existing budget rows and link them as one transfer, preserving their IDs and transaction-allocation behavior.
- Create/Update/Delete, existing-pair linking, backdating, and read-only Budget Admin.
