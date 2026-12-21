# Peoplebase: requirements and design

As of 20 December 2026. A small contact manager of our own, replacing Monica.

## Purpose

Contacts are created wherever you happen to be, often on the phone. On the desktop you add what doesn't fit into an address book: who belongs to whom and how you know someone. An AI should be able to view, use and maintain the same data.

## Decided by the user

- An MVP that is as small, flexible and extensible as possible. Only the core.
- No reminders in the first version (decided on 19 December 2026; a must-have before that). Since 21 December 2026 the calendar on the devices announces dates in advance (below).
- Technology is chosen for this project, not to match other ones. Building something ourselves is fine where it fits better than bending an existing tool.
- No import from Monica as part of the software (decided on 19 December 2026; a must-have before that).
- Everything about a contact can be edited in the browser too (19 December 2026).
- Three views (20 December 2026): **Home** as the start page (the weeks around today: what was lately, what is coming, this day in other years), **People** as the workspace and basis, **Network** for the relationships.
- AI access is part of the core. Sign-in with OAuth, plus app passwords and API keys.
- Test-driven development.
- Multilingual, with English as the first choice and German as the second (20 December 2026).
- The repository is in English only (20 December 2026).
- Several people, each with an account of their own and nothing in common (20 December 2026). Sharing contacts between accounts is not part of it.

## Must have

1. Contacts with first and last name, several phone numbers, emails and addresses, each with a label.
2. Relationships that are shown correctly from both sides.
3. Birthdays, also without a year, on 29 February, and as little of it as is known: the year, month and year, or an estimated year.
4. Two-way sync with eM Client and DAVx5.
5. A birthday calendar in both apps, read-only.
6. Export of all data in an open format.
7. An AI can search, read, create, change and maintain relationships.

In addition: how you know the person, with date, place and who introduced you, a note, gender, deceased with date of death, food, other contact methods (website, Signal and others). Several of these per person: dated notes, events, gift ideas, pets, links (for example to Immich). Requested by the user on 20 December 2026.

Moments (20 December 2026): what you did together, with type (met up, called, wrote, something else), date, place, title, details and everyone who was there. And a button for writing to someone, next to calling and email.

## Not in this version

Messages the app sends itself (mail, push), contacts shared between accounts, everything else from Monica.

## Design (decided by the developer)

One Python service, one data folder.

Every account is a folder of its own with everything in it: vCards, history, keys, sessions, language. The folder is named after the hash of the ID from the identity provider. The alternative, one database with the owner in every row, would need the right condition in every query, and one forgotten condition would show foreign contacts. Here the pages, the sync and the tools of an account only have the objects of this account. For devices the address is the same for everyone and the password decides, so nothing has to change there.

Radicale, embedded, speaks CardDAV/CalDAV and stores the vCards, the only source of contact data. In front of it `dav.py` checks app passwords, records every change and keeps the birthday calendar in sync. SQLite holds everything else: relationships, extras, history, keys. Which module does what is listed in [AGENTS.md](../AGENTS.md#where-things-are).

Rules:

- A new kind of entry needs only one line in `entries.py`. Form, history, search, export and AI then know it.
- A moment is one entry for everyone in it. It is stored once (`entry.people` holds the others) and looks the same from every participant's page. Changing or removing it concerns all of them, and the history shows it for all of them. Participants the form doesn't offer (deleted people, the owner) stay in it.
- An event can be marked "every year", like a wedding. It needs day and month, the year may be missing (`--05-06`). Like a moment it can be about several people and still exists once. It is among what is coming on the start page (with the years since, if known) and in the birthday calendar, with the same reminders. It takes the place of the anniversary the app works out for the same couple and day. No second calendar, every one has to be set up on each device.
- The day somebody died comes round the same way only if it is chosen for that person ("Remember this day every year", needs the full date). It is quiet: no number of years, no reminder.
- The message button opens the first messenger among the contact methods (Signal, WhatsApp, Telegram, Threema), otherwise a text message, preferably to the mobile number.
- App passwords and API keys can have an end (30 days, 90 days, 1 year, or none). Expired access is refused but stays listed until it is renewed or revoked. Renewing gives the same access a new secret, the old one stops working at once. The menu shows a number when something has expired or will within 14 days. A new secret is shown once, on the page after the redirect. Until then it waits in memory, the cookie only holds a ticket for it.
- One contact can be the owner (setting `me`). They are arranged and shown at the centre of the network, come first in the list and when adding a relationship, and are left out where they make no sense: "To complete", the faces on the start page, the participants of a moment.
- The selected person stays selected when changing between People and Network. The browser tab remembers it (`rememberPerson` in `app.js`), the tab one is already in leads back to everyone.
- The form has a fixed order, like other address books, so that a field is where it was last time: name, contact (phones, emails, other ways to get in touch), birthday with the date of death, address, circles, how you met, notes with food, work. Addresses are a card of their own because each one is several lines long. Other ways to get in touch and work are folded unless there is something in them, the date of death shows once the person is marked as deceased. One column on every screen: it reads and tabs in one order, and the header keeps Save in reach. The website of the company is a contact method with the label "Work". Only fields that were changed are saved (`changes` in `forms.py`), because not everything from a device survives the way through a form.
- The type of a phone number, email address or postal address is chosen from a selection, or typed with "Own type…". Each kind suggests its own usual types and those in use for it (`label_suggestions`). In the HTML it is a text field with suggestions, so it works without JavaScript, `rows.js` makes the selection of it. The fields are marked so that password managers leave them alone; for the same reason the one next to an email address has no "email" in its name (`inbox_type`).
- The start page never lists everyone, that is what People is for. `ContactService.home` works out what it shows, and an AI gets the same with `overview`. Anniversaries of the day you met count after 1, 5, 10, 15 … years. "It's been a while" means three months without a moment, and whoever never had one isn't listed, because nothing is known about them. No scores.
- Every account has its own language. It is chosen at the start of each request. Texts are translated only when shown: the common labels are types of the vCard, the history stores only values. So switching changes no data, only the titles in the birthday calendar are computed again. What the user entered is never translated.
- Tools and field names of the MCP endpoint are the same in every language, their descriptions are in English.
- Facts (one line) and interests (a keyword) are entries (20 December 2026, issue #3). Both are added and removed on the page without opening a form, stay in the app and are in search, history and export. An interest is written the way somebody else already has it, nobody has one twice, and clicking it lists everyone who shares it (`/people?interest=…`). Circles say where someone belongs, interests what they like, the two are not mixed. The field "Food" stays. Merging keeps each fact and interest once.
- Promises are entries with a due date and `done` (20 December 2026, issue #5). Ticking off takes one click on the person's page or the start page and is in the history. Nothing is sent. A month or year is due at its end and overdue after it. Open ones are ordered overdue first, then by date, then without a date. The start page shows the next five, if there is any, and `/promises` all of them. What is done stays on the person's page at the end. Those to deleted contacts are hidden.
- The last contact with someone is their latest moment that isn't in the future (`last_contact`). It is calculated, stored nowhere and not in the export. A month or year stays one ("in July 2026"). The page of a person shows it as one line, and the list of people can be sorted by it, longest without contact first: whoever has no moment comes last, whoever has died and the owner are left out. There is none for the owner.
- The map button of a contact asks which map service to open (OpenStreetMap, Google Maps, Apple Maps), unless the account has chosen one in the settings. The choice is a setting of the account like the language, not of the browser. Asking is a `<details>` with plain links, so it works without JavaScript.
- A relationship can have a period (`since`, `until`), both as imprecise as any other date. There is one relationship of a kind per pair, so adding it again changes its period. Its kind can be changed too, on the person's page and over MCP (`relationship_id`): since and until stay, the other direction follows, it is one line in the history, and the new kind has to pass the same checks as a new relationship (decided on 21 December 2026). One that is over stays, after the current ones and quieter. "Until" a year or month that is still running counts as over, "until" a day only after that day.
- On a person's page the relationships are grouped (family, friendship, love, work, everyday). Within a group the closest come first: parents, step-parents, siblings, spouse, engaged, partner, children, stepchildren, grandparents, grandchildren, aunts and uncles, nieces and nephews, cousins, godparents, godchildren (`FAMILY` in `web.py`, which also orders the picker). Two people shown who are together now (spouse, engaged or partner of each other) stand side by side, the second right after the first. Otherwise by name. A group of more than six shows the first five and a button "n more" below them that shows the rest and hides it again ("Show fewer"). Without JavaScript all of them are shown.
- The day a couple (spouse or partner, not engaged) got together counts as an anniversary like the day you met, if the full date is known, it isn't over and both are alive.
- Everyday kinds for people nobody is related to: landlord and tenant, neighbour, acquaintance, and "something else" with a description of up to 40 characters (`custom_label`, for example "piano teacher"), which is shown instead of the kind and reads the same from both sides (decided on 21 December 2026).
- Somebody can need no relationship (`no_relationship` in the extras, set in the list of unconnected people, on their page or over MCP). They are not listed as "not connected yet". Each person in that list has a button that opens their page with the form for a new relationship (`?connect=1`).
- Relationships that can't be true are refused with a reason, in the browser and over MCP (`contradiction` in `relationships.py`). Only what is certain, everything else is allowed, also a second spouse:
  - parent, grandparent, aunt or uncle in both directions, the same for step-parents and for godparents;
  - being one's own ancestor through several people (parents and grandparents);
  - parent, grandparent or sibling together with spouse, engaged, partner, date, lover or ex, and parent or grandparent together with sibling;
  - ex together with spouse, engaged or partner, unless one can have ended before the other began. Engaged, partner and spouse with the same person are allowed together, as a couple goes through them one after the other;
  - a parent who is less than 12 years older than the child, if both full birthdays are known.
- Contradictions that already exist can be changed and removed, and restoring from the history is never refused.
- The database knows its version (`PRAGMA user_version`, the number of steps in `schema.py`). To change the format, append a function to `STEPS` and never change an older one. Each step runs in one transaction, before the first one a copy of the file is kept, and a database from a newer app stops the start.
- The history stores whole vCards, so that undoing gives back exactly the same card. Only embedded photos are cut out and stored once (`photo`), and `history_photo` says where they belong. The text itself contains no reference, so no card can be mistaken for one. A device that writes the same photo in another notation costs one more copy, not one per change.
- Contact methods are in the vCard (`URL`, `IMPP`) and go to the devices. Entries, food and date of death stay in the app.
- Circles (family, friends, work, custom ones) are categories of the vCard, so they go to the devices too.
- "To complete" lists everyone who has neither an answer to "How do you know each other?" nor a relationship, is not deceased and was not skipped.
- After a change right on a person's page, the list beside it and the numbers in the menu are fetched again, so whoever is complete now leaves "To complete" while staying open.
- The start page shows the newest of them with two buttons: "Enrich" opens the person as a sheet (on a phone, their page), where how you met is at the top and everything else can be added too; "Skip" stops asking. There is no text field of its own, so one answer is not written in two places.
- The network shows families as family trees by generation, with friends and work beside them. Only there does the height mean something: every generation has a faint line, named from the owner's point of view if they belong to the family (not on a phone if the tree is wide), and nobody outside the family stands level with one. Pointing at someone only lights up existing lines. `network-layout.js` works out the family trees, `network-lines.js` places everyone else and routes the curves around people and names, `network.js` draws it and handles the interaction.
- The same person view (`person.html`) is used in all three views. Links and forms keep working without JavaScript, only the network needs it.
- Coming back to a window after at least 30 seconds away fetches the page quietly once, so that what changed on a phone meanwhile appears. No polling on a timer. Only pages for reading take part, by marking the parts that may be replaced with `data-refresh` (start page, list and person, history); forms, the settings with a secret shown only once, conflicts and merging never do. Nothing is replaced while somebody is in the middle of something: a field with the focus or a value being changed, typed text not saved yet, an open menu, window or fold, selected text, or a request still running. Search text, the chosen person and where the list and the pane were scrolled stay.
- The note is in the vCard and is the same everywhere. How you met, gender, deceased and relationships exist only in the app.
- The birthday calendar is computed completely from the contacts after every change and at start. Only what differs is written.
- A birthday without a day (`1980`, `1980-05`, `~1980`) stays in the app (`extras.born`), because the vCards of the devices have no way to say that. So it is neither in the calendar nor among the coming birthdays. Everywhere else it is simply the birthday, also for an AI. If a device adds a whole birthday, that one counts. The imprecise one waits hidden behind it and is back if the device removes it. Entering or clearing a birthday in the app replaces both.
- Impossible dates are refused in the form and over MCP: a birth, death or first meeting in the future, and death or first meeting before the birth. They are compared only as precisely as both are known, an estimated year may be off by ten. Only what is being changed is checked, so contacts with such dates from a device still open, sync and can be edited, and restoring is never refused. Moments, notes and events may be in the future.
- Peoplebase sends nothing and runs no job for reminders: the events carry an alarm (`VALARM`), and the calendar app announces it at 9 in the morning, the chosen number of days before (on the day, 1, 3, 7, 14, several or none; 7 and on the day unless chosen otherwise). The choice is a setting of the account and holds for all its devices. Apps may ignore alarms of a calendar they don't own, see [the trial](device-trial.md). Somebody who has died keeps the birthday in the calendar, without alarms.
- Radicale's own birthday view is not used: it skips birthdays in the form `--0506` and offers no sync token.
- Overwriting without a matching version (`If-Match`) is rejected.
- A device that changed a contact offline while it was changed elsewhere (`412` from Radicale) is not simply turned away (`conflicts.py`, `Dav._settle`). The version it started from is the one in the history whose ETag is its `If-Match`. If both sides changed different properties, the app joins them, saves the result in the device's name and answers without an ETag, so the device loads it. A property is every line of one name together (all `TEL` lines with their labels), unknown ones too. `VERSION`, `PRODID`, `REV` and `UID` don't count, they are rewritten by every program. If both changed the same property differently, or the version it started from is unknown, the device gets `412` as before and takes the current card, and its version is kept in `sync_conflict` under the name of its app password. The contact page and the start page say so. The owner chooses field by field what to keep (saved like an edit, so it is in the history and can be undone), or keeps everything as it is, which drops the device's version. An AI sees open conflicts in `get_contact` but can't settle them. Erasing a contact erases its conflicts.
- The address book as a whole can't be deleted or replaced by an app.
- Relationships of deleted contacts are kept, hidden, and are back after restoring.
- Deleted contacts are erased for good 30 days after their deletion, when the app starts and every night at three (decided by the user on 20 December 2026, `erase_expired`).
- Erasing for good (`ContactService.erase`) is a second step, only for contacts that are already deleted, on the page "History". It removes all versions, extras, entries, relationships and photos, and takes the person out of the moments of others, out of "introduced by" and out of `me`, also inside the history, so that undoing brings nothing back. A change that was only about them disappears. The database is written anew, and the copy from the last update is deleted, because it contains everyone.
- Erasing also clears what Radicale remembers about deleted files. The devices then compare all contacts once, nothing is lost.
- Erasing someone who was merged away ends the undoing of that merge. What it changed for the contact that stayed remains in the history as single changes.
- A changed birthday has to fit parents and children too (12 years, see above), in the browser and over MCP. Devices are never refused.
- Duplicates (`duplicates.py`): the same name in any order, without case and accents, also the nickname. The same email or mobile number, if the first names don't contradict each other. A landline only together with a first name that fits, because people who live together share it. Never with different birthdays unless name and number agree, never two people with a relationship, and never a pair marked as "not the same person" (table `distinct_pair`). The address doesn't count.
- The hint is a quiet line: on the page of the contact, and above the list in People and "To complete". Adding someone similar asks first. Over MCP it is refused until the AI says that it is someone else.
- Merging (`merging.py`): the person chooses where single values differ, the more complete one is preselected. Values that fit are no question (`1980` and `6 May 1980`), a day and a year can be joined, notes and similar texts too. Lists are united, unknown fields of the card are kept. What can't be kept is named before: a second label of the same number, a second value of a field that a card can have only once (like TZ), a name that was only displayed, the relationship between the two, and a period that doesn't fit. A relationship that would contradict another one is reported, and the merge refused.
- New fields are merged without doing anything, as long as they are in `NO_EXTRAS` or the fields of `vcard.py` and have a label. A test checks that.
- The UID that stays is the owner's, otherwise the one with more connections, otherwise the older one. The other contact is deleted like any other, so devices see one changed and one deleted card.
- What a device stores comes first. Editing changes only the line it is about, with the types and labels that only the device knows, and lists inside a line stay lists. A name the device displays in its own way ("Muster, Anna", "Mum") keeps that form. `tests/test_device_cards.py` has the cards as eM Client and DAVx5 write them.
- The address in an `IMPP` line is percent-encoded, otherwise DAVx5 hides it. DAVx5 keeps only its scheme, so the name of the service is read from there if `X-SERVICE-TYPE` is missing.
- Devices are offered vCard 3.0 only. Radicale also offers 4.0 as soon as vobject 1.0 is installed, and DAVx5 then writes it.
- Circles are renamed, merged and removed for everyone at once in the settings.
- The settings lead to "About and licences" (`/about`): the version, the licence (AGPL-3.0-only), a link to the source and the packages the app ships with. The list is `licenses.json`, written by `scripts/notices.py` together with `THIRD-PARTY-NOTICES.md`; a test fails if it no longer matches `uv.lock`. The address of the source is `SOURCE_URL` in `about.py`, whoever runs a changed version points it at their own copy.
- Several changes that belong together are an action (`ContactService._act`). They share a number in the history (`history.action`), appear there as one line and are undone together. Undoing is the same thing with before and after swapped, so it can be undone too. It is refused if one of the things changed has changed again since, and says which. Something new is no obstacle.
- Every line in the history can unfold what it changed, field by field, with the labels and values the app shows elsewhere (`changes.py`). It is computed from the stored before and after, nothing extra is stored. Only what a person sees counts: what devices change on their own (`REV`, `PRODID`, `SORT-STRING`, the order of lines and values, folding, the spelling of types) is no change, and changes to lines the app doesn't show are one line "Other details". Long texts are shown whole before and after. In an action the changes are grouped by person, and people with the same changes, for example after renaming a circle, are named together. `get_history` gives the same in one line per change.
- An action survives an interruption: the database takes all changes in one transaction, including what the cards are supposed to become. Then the cards are written one by one, the deletion last. Whatever is still open is completed at the next start, or before the next action.
- What you wrote about someone in texts of others stays, and so do the cards of others, for example a group card from a device that lists its members.
- Erasing is deliberately not offered to an AI over MCP: it can't be undone, so a person has to do it.

## Order

1. Sync, 2. contacts and relationships, 3. AI and sign-in, 4. interface and export, 5. trial with both apps, 6. operation and move (only after approval).
